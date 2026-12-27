#!/usr/bin/env python3
"""Exercise the real SQLite feed, journal, accounting and unmodified JS reader."""
from pathlib import Path
import hashlib
import importlib.util
import json
import subprocess
import unittest

spec = importlib.util.spec_from_file_location('fixture', Path(__file__).with_name('hermes-canonical-feed.py'))
fx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fx)


class CompactTests(unittest.TestCase):
    setUp = fx.FeedTests.setUp
    database = fx.FeedTests.database
    options = fx.FeedTests.options
    cli = fx.FeedTests.cli
    files = fx.FeedTests.files

    def tick(self, minute):
        result = self.cli(self.options(f'2024-03-04T10:{minute:02d}:00Z') + ['--compact-history'])
        self.assertEqual(result.returncode, 0, result.stderr[-512:])
        return json.loads(self.history.read_bytes())

    def test_migrate_and_cross_limit_transactionally(self):
        db = self.database()
        for n in range(1023):
            fx.insert(db, fx.row(session_id=f'item-{n}'))
        db.commit()
        self.assertEqual(self.cli().returncode, 0)
        before = self.files()
        fx.insert(db, fx.row(session_id='new', input_tokens=900000))
        db.execute('UPDATE session_model_usage SET input_tokens=input_tokens+1')
        db.commit()
        self.assertEqual(self.cli(self.options('2024-03-04T10:01:00Z')).returncode, 2)
        self.assertEqual(before, self.files())
        view = self.tick(1)
        self.assertEqual(view['coverage']['observed']['total_tokens'], 1024)
        self.assertIn(len(view['sources']), (513,514))  # event tail, group, optional gap witness
        self.assertLess(len(view['buckets']['day'][0]['sources']),len(view['sources']))
        self.assertEqual(len(view['events']), 512)
        self.assertEqual(len(json.loads(self.canonical.read_bytes())['rows']), 1025)
        self.assertEqual(json.loads(self.usage.read_bytes())['sources'][0]['windows']['history'],
                         1024*156+900056)
        journal = json.loads(self.state.read_bytes())
        self.assertEqual(len(journal['sources']), 1025)
        self.assertEqual(journal['schemaVersion'], 2)
        saved = self.files()
        self.tick(1)
        self.assertEqual(saved, self.files())
        db.execute("UPDATE session_model_usage SET input_tokens=0 WHERE session_id='item-1'")
        db.execute("UPDATE session_model_usage SET input_tokens=input_tokens+200 WHERE session_id='item-2'")
        db.execute("DELETE FROM session_model_usage WHERE session_id='item-3'")
        db.commit()
        view = self.tick(2)
        self.assertEqual(view['coverage']['observed']['total_tokens'], 1224)
        self.assertEqual(view['coverage']['events']['reset'], 1)
        self.assertEqual(view['coverage']['events']['missing'], 1)
        for buckets in view['buckets'].values():
            cells = buckets[-1]['sources']
            self.assertEqual(sum(c['counts']['total_tokens'] for c in cells), 1224)
            self.assertEqual(max(c['coveredSeconds'] for c in cells), 120)
        js = fx.FEED.with_name('history_consumer.js').read_text()
        command = js + "\nconsole.log(parseHistory(require('fs').readFileSync(0,'utf8')).state)"
        self.assertEqual(subprocess.check_output(['node','-e',command], input=self.history.read_bytes()).strip(), b'observed')
        saved = self.files()
        self.assertEqual(self.cli(self.options('2024-03-04T10:03:00Z')).returncode, 2)
        self.assertEqual(saved, self.files())
        fx.insert(db, fx.row(session_id='item-3', input_tokens=1234567))
        db.commit()
        view = self.tick(3)
        self.assertEqual(view['coverage']['events']['reappeared'], 1)
        self.assertEqual(view['coverage']['observed']['total_tokens'], 1224)

    def test_missing_member_does_not_turn_partial_data_into_a_complete_zero(self):
        history = fx.load().adapter_module().history_module()

        def snapshot(first):
            sources = [dict(id=f'{i:064x}', profile='default', provider='openai-codex',
                            attribution='unattributed', counts=history.zeros()) for i in range(first,1025)]
            return dict(profile='default',record=history.accounting_record(sources,'default'),sources=sources)

        prior = history.observe(None,snapshot(1),observed_at='2024-03-04T10:00:00Z',timezone='UTC')
        current = history.observe(prior,snapshot(0),observed_at='2024-03-04T10:01:00Z',timezone='UTC',compact=True)
        public = history.project_history(current)
        # The reader flags partial coverage by comparing known and selected
        # rows. Session zero has no interval and is outside the event tail.
        self.assertNotIn('0'*64,{e['sourceId'] for e in public['events']})
        for buckets in public['buckets'].values():
            cells = buckets[0]['sources']
            self.assertLess(len(cells),len(public['sources']))
            self.assertEqual(sum(c['counts']['total_tokens'] for c in cells),0)

    def test_dense_transaction_migrates_and_advances(self):
        from copy import deepcopy
        from datetime import date, timedelta
        import shutil

        adapter = fx.load().adapter_module()
        history = adapter.history_module()
        db = self.database()
        for i in range(1023):
            fx.insert(db, fx.row(session_id=f'DENSE_{i}'))
        db.commit()
        last = date(2024, 12, 31)
        dates = ({date(year, 1, 2) for year in range(2020, 2024)} |
                 {date(2024, month, 1) for month in range(1, 13)} |
                 {last - timedelta(weeks=i) for i in range(13)} |
                 {last - timedelta(days=i) for i in range(31)})
        first = self.cli(self.options(f'{min(dates)}T10:00:00Z'))
        self.assertEqual(first.returncode, 0, first.stderr)
        state = json.loads(self.state.read_bytes())
        canonical = json.loads(self.canonical.read_bytes())
        # Measure one stationary source across every retained calendar bucket.
        # Replicate its zero intervals, not its identity or cumulative counters.
        sample = adapter.canonical_snapshot(canonical['rows'][:1], 'default')
        template = None
        for day in sorted(dates):
            for minute in ('00', '01'):
                template = history.observe(template, sample, observed_at=f'{day}T10:{minute}:00Z', timezone='UTC')
        assert template is not None
        ids = sorted(state['sources'])
        self.assertEqual(len(ids), 1024)
        state['observedAt'] = canonical['observedAt'] = template['observedAt']
        state['generation'] = state['transaction']['generation'] = template['generation']
        for source in state['sources'].values():
            source['lastObservedAt'] = state['observedAt']
            source['coverage'] = deepcopy(template['coverage'])
            source['coverage']['prunedEvents'] = state['generation']
        state['events'] = []
        for identity in ids[-history.MAX_EVENTS:]:
            state['events'].append(dict(template['events'][-1], sourceId=identity))
            state['sources'][identity]['coverage']['prunedEvents'] -= 1
        state['coverage'] = history.aggregate_coverage(s['coverage'] for s in state['sources'].values())
        state['buckets'] = template['buckets']
        for buckets in state['buckets'].values():
            for bucket in buckets:
                bucket['sources'] = dict.fromkeys(ids, next(iter(bucket['sources'].values())))
        records = adapter.export_records(history, state)
        for key, path in (('accounting', self.usage), ('history', self.history)):
            payload = adapter.payload_bytes(records[key])
            state['transaction']['targets'][key]['payload'] = hashlib.sha256(payload).hexdigest()
            path.write_bytes(payload)
        self.state.write_bytes(adapter.payload_bytes(state))
        self.canonical.write_bytes(adapter.payload_bytes(canonical))
        del records, state, payload

        db.execute("UPDATE session_model_usage SET input_tokens=111 WHERE session_id='PRIVATE_SESSION'")
        fx.insert(db, fx.row(session_id='new-1025'))
        db.commit()
        result = self.cli(self.options(f'{last}T10:02:00Z')+['--compact-history'])
        self.assertEqual(result.returncode, 0, result.stderr)
        public = json.loads(self.history.read_bytes())
        cells = sum(len(b['sources']) for bs in public['buckets'].values() for b in bs)
        self.assertLess(cells, 62464)
        self.assertIn(len(public['sources']), (513,514))
        self.assertLess(len(public['buckets']['day'][-1]['sources']),len(public['sources']))
        private = json.loads(self.state.read_bytes())
        self.assertEqual(sum(sum(c is not None for c in b['columns'])
                             for bs in private['buckets'].values() for b in bs),62464)
        second = self.cli(self.options(f'{last}T10:03:00Z')+['--compact-history'])
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(sum(s['counts']['total_tokens'] for s in public['buckets']['day'][-1]['sources']), 11)
        program = fx.FEED.with_name('history_consumer.js').read_text() + '''
const report = parseHistory(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify([report.state, report.summaries.map(s => s.value)]));'''
        node = shutil.which('node')
        assert node is not None, 'Node is required for plugin readback'
        with self.history.open('rb') as stream:
            parsed = subprocess.run([node, '-e', program], stdin=stream, capture_output=True, text=True, timeout=10)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertEqual(json.loads(parsed.stdout), ['observed', [11, 11, 11, 11]])
        print('CAPACITY_MIGRATION_PROOF=' + json.dumps({'cells': cells, 'journal': self.state.stat().st_size,
                                                  'public': self.history.stat().st_size}))

    def test_large_private_snapshot_and_closed_ceiling(self):
        import resource
        import time
        db = self.database()
        for n in range(4095):
            fx.insert(db, fx.row(session_id=f'many-{n}'))
        db.commit()
        for i in range(3):
            if i:
                db.execute('UPDATE session_model_usage SET input_tokens=input_tokens+1')
                db.commit()
            start = time.monotonic()
            view = self.tick(i)
            print('measurement', i, 'seconds', round(time.monotonic()-start,3),
                  'peak_KiB', resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                  'journal', self.state.stat().st_size)
            self.assertEqual(view['coverage']['observed']['total_tokens'], 4096*i)
            self.assertLessEqual(len(view['sources']), 1024)
        before = self.files()
        fx.insert(db, fx.row(session_id='over')); db.commit()
        result = self.cli(self.options('2024-03-04T10:03:00Z')+['--compact-history'])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(before, self.files())

    def test_api_calls_do_not_disappear_in_zero_cells(self):
        db = self.database()
        self.tick(0)
        db.execute('UPDATE session_model_usage SET api_call_count=2'); db.commit()
        self.tick(1)
        view = self.tick(2)
        cell = view['buckets']['day'][0]['sources'][0]
        self.assertEqual((cell['counts']['total_tokens'], cell['counts']['api_call_count'], cell['intervals']), (0,1,2))
        journal = json.loads(self.state.read_bytes())
        journal['buckets']['day'][0]['columns'][0] = [True, 1]
        self.state.write_text(json.dumps(journal))
        saved = self.files()
        self.assertEqual(self.cli(self.options('2024-03-04T10:03:00Z')+['--compact-history']).returncode, 2)
        self.assertEqual(saved, self.files())


if __name__ == '__main__':
    unittest.main()
