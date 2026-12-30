"""Run only in an isolated home with the candidate native updater on disk."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-router-stats'))
import hermes_accounting as accounting
import usage_history as history

SERIES = 'ab' * 32
FIELDS = accounting.COUNTERS[:4]
BUCKET = ('inputTokens', 'outputTokens', 'cacheReadInputTokens', 'cacheCreationInputTokens')


class NativeCalendar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.state = self.home / 'state/omarchy/hermes-token-accounting/successor/state.json'
        self.state.parent.mkdir(parents=True)
        self.hermes = self.home / '.hermes'
        self.hermes.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), HERMES_HOME=str(self.hermes),
                        XDG_CACHE_HOME=str(self.home / 'cache'), XDG_CONFIG_HOME=str(self.home / 'config'),
                        XDG_STATE_HOME=str(self.home / 'state'), XDG_DATA_HOME=str(self.home / 'data'), TZ='UTC')
        self.now = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=1)
        # Keep the fixture and the real subprocess on the same local day even
        # when a suite starts at UTC midnight or straddles it.
        if self.now.hour in (0, 23):
            self.env['TZ'] = 'Etc/GMT-12'
            self.now = self.now.astimezone(ZoneInfo(self.env['TZ']))
        self.yesterday = (self.now - timedelta(days=1)).replace(hour=22, minute=10)
        self.key = ('conversation', 'test-model', 'openai-codex', 'https://chatgpt.com/backend-api/codex', 'oauth', '')
        self.rows = {}
        self.journal = None

    def row(self, counts, *, key=None, first=None, last=None):
        key = key or self.key
        row = dict(zip(accounting.KEY_FIELDS, key), **dict(zip(FIELDS, counts)))
        row.update(first_seen=(first or self.yesterday).timestamp(), last_seen=(last or self.now).timestamp(),
                   reasoning_tokens=0, api_call_count=0)
        self.rows[key] = row
        return row

    def observe(self, when, *, profile='default', series=SERIES, zone=None):
        rows = []
        for key, row in self.rows.items():
            rows.append(dict(row, session_id=accounting.usage_identity(key), model='canonical-route',
                             billing_provider=accounting.admitted_provider(key[2], key[3]),
                             billing_base_url='', billing_mode='', task='', sourceProfile=profile))
        snap = accounting.canonical_snapshot(rows, 'default')
        self.journal = history.observe(self.journal, snap, observed_at=history.stamp(when),
                                       timezone=zone or self.env['TZ'], cloud_series=series, compact=True)
        # The actual writer commits private columns, not public folded IDs.
        self.publish()

    def publish(self):
        paths = {'state': self.state, 'history': self.state.with_name('history.json'),
                 'accounting': self.state.with_name('usage.json')}
        old, preimage = accounting.read_history_state(history, self.state)
        accounting._commit_history(history, paths, old, preimage, self.journal)

    def plant(self, extra=0):
        with sqlite3.connect(self.hermes / 'state.db') as db:
            db.executescript('''
                CREATE TABLE sessions(id TEXT, model TEXT, started_at REAL, ended_at REAL,
                                      billing_provider TEXT, input_tokens INTEGER);
                CREATE TABLE messages(session_id TEXT, role TEXT, timestamp REAL);
                CREATE TABLE session_model_usage(session_id TEXT, model TEXT, billing_provider TEXT,
                    billing_base_url TEXT, billing_mode TEXT, task TEXT, input_tokens INTEGER,
                    output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
                    first_seen REAL, last_seen REAL);
            ''')
            for key, r in self.rows.items():
                db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?)',
                           (key[0], key[1], r['first_seen'], r['last_seen'], key[2], r['input_tokens'] + extra))
                db.execute('INSERT INTO session_model_usage VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           (*key, *(r[k] for k in FIELDS), r['first_seen'], r['last_seen']))
                db.execute('INSERT INTO messages VALUES(?,?,?)', (key[0], 'user', self.now.timestamp()))

    def read(self, provider='codex', mode='--force'):
        exe = os.environ['NATIVE_AGENTS_TEST_BIN']
        r = subprocess.run([exe, 'usage', 'update', mode, provider], env=self.env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        pub = self.home / f'state/omarchy/agents/usage/{provider}.json'
        return json.loads(pub.read_bytes())

    def check(self, rec, recorded, today, yesterday=0):
        models = rec['modelUsage']
        self.assertEqual([sum(int(m[k]) for m in models.values()) for k in BUCKET], recorded)
        self.assertEqual(rec['todayTotalTokens'], today)
        self.assertEqual(sum(rec['todayTokensByModel'].values()), today)
        days = {d['date']: d['messageCount'] for d in rec['recentDays']}
        self.assertEqual(days[self.now.date().isoformat()], today)
        self.assertEqual(days[self.yesterday.date().isoformat()], yesterday)
        self.assertNotIn('conversation', json.dumps(rec))
        self.assertNotIn(accounting.usage_identity(self.key), json.dumps(rec))

    def history_for_span(self, **opts):
        self.row([100, 10, 10, 3], last=self.yesterday)
        self.observe(self.yesterday, **opts)
        self.row([104, 11, 12, 4], last=self.yesterday + timedelta(minutes=1))
        self.observe(self.yesterday + timedelta(minutes=1), **opts)
        # A jump across midnight (or a long gap) is not a measured daily increase.
        self.row([180, 16, 19, 7], last=self.now - timedelta(minutes=1))
        self.observe(self.now - timedelta(minutes=1), **opts)
        self.row([201, 17, 22, 9])
        self.observe(self.now, **opts)

    def test_split_once_and_keep_native_same_day_and_residual(self):
        self.history_for_span()
        self.row([11, 5, 3, 1], key=('fresh', *self.key[1:]), first=self.now)
        self.plant(extra=7)
        copy = self.hermes / 'profiles/work/state.db'
        copy.parent.mkdir(parents=True)
        shutil.copyfile(self.hermes / 'state.db', copy)
        inputs = [self.state, self.hermes / 'state.db', copy]
        digests = lambda: [hashlib.sha256(f.read_bytes()).digest() for f in inputs]
        before = digests()
        for mode in ('--force', '--limits-only', '--force'):
            with self.subTest(mode=mode):
                rec = self.read(mode=mode)
                self.check(rec, [226, 22, 25, 10], 27 + 20 + 7, 8)
                self.assertEqual((rec['totalSessions'], rec['totalPrompts']), (2, 2))
        self.assertEqual(digests(), before)

    def test_same_day_already_dated(self):
        self.row([100, 1, 5, 4], first=self.now - timedelta(seconds=70))
        self.observe(self.now - timedelta(minutes=1))
        self.row([111, 2, 5, 4], first=self.now - timedelta(seconds=70))
        self.observe(self.now)
        self.plant()
        self.check(self.read(), [111, 2, 5, 4], 122)

    def test_alias_and_unicode_route(self):
        self.key = ('conversation-☕', 'grok', 'xai-oauth', 'https://cli-chat-proxy.grok.com/v1', 'oauth', '')
        self.history_for_span()
        self.plant()
        self.check(self.read('grok'), [201, 17, 22, 9], 27, 8)

    def test_missing_or_damaged_journal_does_not_invent_dates(self):
        self.row([200, 8, 2, 1])
        self.plant()
        self.check(self.read(), [200, 8, 2, 1], 0)
        self.state.write_bytes(b'{}')
        self.state.chmod(0o600)
        self.check(self.read(), [200, 8, 2, 1], 0)

    def test_wrong_profile(self):
        self.history_for_span(profile='work')
        self.plant()
        self.check(self.read(), [201, 17, 22, 9], 0)

    def test_wrong_series(self):
        self.history_for_span(series='cd' * 32)
        self.plant()
        self.check(self.read(), [201, 17, 22, 9], 0)

    def test_wrong_timezone(self):
        self.history_for_span(zone='Pacific/Kiritimati')
        self.plant()
        self.check(self.read(), [201, 17, 22, 9], 0)

    def test_smaller_native_counter_refuses_entire_split(self):
        self.history_for_span()
        self.row([201, 16, 22, 9])
        self.plant()
        self.check(self.read(), [201, 16, 22, 9], 0)

    def test_reset_does_not_redate_the_previous_incarnation(self):
        self.history_for_span()
        self.row([2, 0, 1, 0])
        self.observe(self.now + timedelta(seconds=1))
        self.plant()
        self.check(self.read(), [2, 0, 1, 0], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
