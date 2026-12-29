#!/usr/bin/env python3
"""Drive an actual native LocalStatistics.qml formatter from the offline sampler."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load('local-metrics-summary')
tasks = load('local-live-consumer')
c = fixture.c

# Use translation keys to check the actual branches, not an English snapshot.
SCRIPT = r'''
const vm = require('node:vm')
const [source, cases] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'))
const functions = source.slice(source.indexOf('  function numeric('), source.lastIndexOf('\n}'))
const key = k => k.replace('agents.router.', '')
const ctx = vm.createContext({Commons: {I18n: {t:key, tn:key, formatNumber:String}}})
ctx.root = ctx
vm.runInContext('String.prototype.arg = function(v) {return this + ":" + v}\n' + functions, ctx)
console.log(JSON.stringify(cases.map(([provider, at]) => {
  ctx.nowMs = at * 1000
  ctx.provider = provider
  return ctx.formatStatus()
})))
'''


class NativeRouter(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ledger = c.Ledger(Path(temp.name) / 'synthetic.db')
        self.addCleanup(self.ledger.db.close)

    def record(self, metrics=fixture.METRICS, at=100):
        def worker(model, pid, for_slots=False):
            if for_slots:
                raise ValueError('fixture: no slot admission')
            return 'worker:20:888', 9001

        with patch.object(c, 'get', side_effect=[fixture.LISTING, metrics]) as get, \
             patch.object(c, 'worker', side_effect=worker), patch.object(c, 'router_pid', return_value=10):
            live = c.sample(self.ledger, at, sampler=c.LiveSampler())
        self.assertEqual([call.args[1] for call in get.call_args_list], ['/models', '/metrics'])
        self.assertEqual(live['models'][0]['engineMetrics']['observedAt'], at)
        return self.ledger.record(at, live)

    def render(self, *cases):
        result = subprocess.run(['node', '-e', SCRIPT], input=json.dumps([self.source, cases]),
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_refused_slots_do_not_hide_measured_activity_or_averages(self):
        active = self.record(fixture.METRICS + '\nllamacpp:requests_deferred 2')
        idle = self.record(fixture.EMPTY_BUCKETS.replace('requests_processing 1', 'requests_processing 0'), at=105)
        busy, quiet, expired = self.render((active, 104), (idle, 109), (idle, 135))
        self.assertIn('loaded:1:1', busy)
        self.assertIn('heretic · processing', busy)
        self.assertIn('requests:1:2:—', busy)
        self.assertIn('generation:32.25 · prompt:1234.5', busy)
        self.assertIn('loaded:1:0', quiet)
        self.assertIn('heretic · idle', quiet)
        self.assertIn('generation:10 · prompt:400', quiet)
        for text in (busy, quiet):
            self.assertIn('averages', text)
            self.assertNotRegex(text, 'unknown|unavailable|sampled:|occupancy:|context:|lastSample:|samples:')
        self.assertIn('stale', expired)
        self.assertIn('observed:0:0:0', expired)
        self.assertNotRegex(expired, 'idle|processing|generation:|prompt:')

    def test_missing_activity_is_not_idle_and_bad_bindings_cannot_renew_a_rate(self):
        record = self.record()
        row = record['localLive']['models'][0]
        row['engineMetrics'].update(activeRequests=None, promptTokPerSec=None)
        invalid = []
        for field, value in [('workerIdentity', 'other'), ('observedAt', 101), ('observedAt', 72),
                             ('contract', 'invalid'), ('generationTokPerSec', '3'), ('activeRequests', False)]:
            bad = copy.deepcopy(record)
            bad['localLive']['models'][0]['engineMetrics'][field] = value
            invalid.append((bad, 104))
        partial, *refused = self.render((record, 104), *invalid)
        self.assertIn('generation:32.25', partial)
        self.assertNotRegex(partial, 'idle|loaded:1:0|prompt:')
        for text in refused:
            self.assertNotRegex(text, 'idle|loaded:1:0|generation:|averages')
            self.assertIn('observed:0:0:0', text)

    def test_current_tasks_take_priority_by_phase_and_expire_independently(self):
        record = tasks.fixture_live(self.ledger, 110, 'generation')
        row = record['localLive']['models'][0]
        row['engineMetrics'] = c.engine_metrics(fixture.METRICS, row['workerIdentity'], 110)
        now, later = self.render((record, 110), (record, 135))
        self.assertIn('generation:2 · prompt:4', now)
        self.assertIn('context:30:4096:4', now)
        self.assertNotIn('averages', now)
        self.assertIn('generation:2', later)
        self.assertIn('averages', later)
        self.assertIn('prompt:1234.5', later)
        self.assertNotRegex(later, 'generation:32|prompt:4')

    def test_measured_zero_and_optional_cache_values_survive_missing_slot_details(self):
        record = self.record(fixture.METRICS + '\nllamacpp:requests_deferred 0'
                             + '\nllamacpp:kv_cache_usage_ratio .125\nllamacpp:kv_cache_tokens 0')
        invalid = copy.deepcopy(record)
        invalid['localLive']['models'][0]['engineMetrics'].update(
            queuedRequests=-1, kvCacheUsageRatio=1.1, kvCacheTokens='0')
        valid, missing = self.render((record, 100), (invalid, 100))
        self.assertIn('requests:1:0:—', valid)
        self.assertIn('occupancy:0 · 12.5%', valid)
        self.assertIn('requests:1:—:—', missing)
        self.assertNotIn('occupancy:', missing)
        self.assertIn('generation:32.25', missing)

    def test_empty_and_shared_workers_and_unbound_publications(self):
        record = self.record()
        live = record['localLive']
        live['models'].append({'model': 'other', 'state': 'shared worker (counted once)'})
        empty = copy.deepcopy(record)
        empty['localLive'].update(status='No loaded model', models=[])
        invalid = copy.deepcopy(record)
        invalid['localLive']['models'][1]['model'] = 'heretic'
        once, none, duplicate, future = self.render((record, 104), (empty, 104), (invalid, 104), (record, 99))
        self.assertIn('loaded:2:1', once)
        self.assertEqual(once.count('generation:32.25'), 1)
        self.assertIn('noModel', none)
        for text in (none, duplicate, future):
            self.assertNotRegex(text, 'requests:|processing|generation:|averages')
            self.assertIn('observed:0:0:0', text)

    def test_each_task_phase_keeps_its_original_sample_window(self):
        record = tasks.fixture_live(self.ledger, 110, 'generation')
        row = record['localLive']['models'][0]
        row.update(promptWindowSec=2, promptTokPerSec=10)
        status, = self.render((record, 110))
        self.assertIn('generation:2\nsampled:5', status)
        self.assertIn('prompt:10\nsampled:2', status)

    def test_native_and_managed_live_records_are_not_interchangeable(self):
        record = self.record()
        live = record['localLive']
        live.pop('contract')
        live['models'][0].update(state='processing', metricsState='available', activeRequests=1,
                                 engineRates={'generation': 19.5})
        live['status'] = '1 loaded model(s) · 1 processing'
        native, = self.render((record, 105))
        self.assertIn('generation:19.5', native)
        self.assertNotIn('generation:32.25', native)


if __name__ == '__main__':
    NativeRouter.source = Path(sys.argv.pop(1)).read_text()
    unittest.main(verbosity=2)
