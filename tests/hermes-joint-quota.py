#!/usr/bin/env python3
"""Offline regression tests for the opt-in shared-pool sampler."""
from pathlib import Path
import importlib.util
import json
import subprocess
import sys
import unittest

spec = importlib.util.spec_from_file_location('shared_fixture', Path(__file__).with_name('hermes-quota-consumer.py'))
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
f = ui.f
A, B = f.A, f.B
FLAGS = ('--shared-profile', 'second')


class JointTests(unittest.TestCase):
    cli = f.CalibrationTests.cli
    inputs = f.CalibrationTests.inputs
    consumer = ui.ConsumerTests.consumer

    def setUp(self):
        f.CalibrationTests.setUp(self)
        self.second = 750000
        self.principal_tiers = {A: 'team', B: 'Hermes'}
        self.rows = 0

    def publish(self, when=None):
        self.inputs()
        record = json.loads(self.canonical.read_bytes())
        record['profileBindings'] = {'second':'e'*64,'other':'f'*64}
        record['cloudSeries'] = 'a'*64
        if when:
            record['observedAt'] = f.stamp(when)
        base = record['rows'][0]
        record['rows'].append(dict(base, sourceProfile='second',session_id='d'*64,input_tokens=self.second))
        record['rows'].append(dict(base, sourceProfile='other',session_id='e'*64,input_tokens=self.second*15))
        for i in range(self.rows):
            record['rows'].append(dict(base, session_id=f.digest(['row', i]), input_tokens=1000000))
        f.private_json(self.canonical,record)

    def pair(self, a=0, b=0, seconds=600, noise=0, skew=0):
        self.time += seconds
        self.counter += 1000*a + noise
        self.second += 4000*b
        self.used[A] += .01*a
        self.used[B] += .01*b
        self.publish(self.time-skew)
        return self.cli(*FLAGS)

    def saved(self):
        return self.state.read_bytes(), self.output.read_bytes()

    def test_only_a_new_tick_can_close_a_pending_interval(self):
        self.publish(); self.cli(*FLAGS)
        self.pair(1,0,seconds=240)
        row = self.pair(0,0,seconds=60,noise=400)['accounts'][0]
        self.assertEqual((row['reason'],row['sampleCount'],row['estimate']), ('resolution',0,None))
        self.assertEqual(json.loads(self.state.read_bytes())['segment']['tokens'],1400)
        self.pair(0,1,seconds=300)
        samples = json.loads(self.state.read_bytes())['samples']
        self.assertEqual([(s['tokens'],s['points']) for s in samples], [(5400,[1,1])])

    def test_simultaneous_churn_does_not_hide_a_counter_reset(self):
        self.publish(); self.cli(*FLAGS)
        for n in (1,0):
            self.assertEqual(self.pair(1,2)['accounts'][0]['sampleCount'],1)
            self.rows = n
            self.counter = 2 if n else 1
            record = self.pair(0,1)
            self.assertEqual([(r['reason'],r['sampleCount']) for r in record['accounts']],
                             [('counter-reset',0)]*2)

    def short_window(self, reset, percent=.4):
        provider = self.quota/('codex-hermes-'+A+'.json')
        value = json.loads(provider.read_bytes())
        value['limits'][1:] = [dict(label='5-hour window', title='Short',
                                   percent=percent, resetsAt=f.stamp(reset))]
        f.private_json(provider,value)
        path = self.quota/'.hermes-codex-publication'
        manifest = json.loads(path.read_bytes())
        manifest['files'][provider.name] = f.hashlib.sha256(provider.read_bytes()).hexdigest()
        f.private_json(path,manifest)

    def repoll(self, offset, expected=0):
        self.time = f.NOW+offset
        feed = json.loads(self.canonical.read_bytes())
        feed['observedAt'] = f.stamp(self.time)
        f.private_json(self.canonical,feed)
        return self.cli(*FLAGS,expected=expected)

    def test_unchanged_publication_during_short_rollover_is_a_noop(self):
        self.publish(); self.short_window(f.NOW+30); self.cli(*FLAGS)
        initial = self.saved()
        for offset in (60,180,360):
            row = self.repoll(offset)
            self.assertEqual(self.saved(),initial)
            self.assertEqual(row['validUntil'],f.NOW+120)
        self.repoll(361,expected=2)
        self.assertEqual(self.saved(),initial)
        self.pair(1,1)
        self.assertEqual(json.loads(self.state.read_bytes())['samples'][0]['tokens'],5000)

    def test_changed_short_window_cannot_masquerade_as_same_weekly_scan(self):
        self.publish(); self.short_window(f.NOW+180); self.cli(*FLAGS)
        initial = self.saved()
        self.short_window(f.NOW+180,percent=.5)
        self.repoll(60,expected=2)
        self.short_window(f.NOW+30,percent=.5)
        self.repoll(61,expected=2)
        self.assertEqual(initial,self.saved())

    def test_new_expired_windows_and_weekly_rollover_are_never_repeats(self):
        self.publish(); self.short_window(f.NOW-1); self.cli(*FLAGS,expected=2)
        self.assertFalse(self.state.exists() or self.output.exists())
        self.principal_resets[A] = f.NOW+30
        self.publish(); self.short_window(f.NOW+10); self.cli(*FLAGS)
        initial = self.saved()
        self.repoll(60,expected=2)
        self.principal_resets.clear()
        self.time += 300; self.publish(); self.short_window(self.time-1)
        self.cli(*FLAGS,expected=2)
        self.assertEqual(initial,self.saved())

    def test_repeat_after_short_reset_never_recreates_missing_output(self):
        self.publish(); self.short_window(f.NOW+30); self.cli(*FLAGS)
        previous = self.state.read_bytes()
        self.output.unlink()
        self.repoll(60,expected=2)
        self.assertFalse(self.output.exists())
        self.assertEqual(previous,self.state.read_bytes())

    def test_new_batch_at_feed_expiry_is_not_admitted(self):
        self.publish(self.time-120)
        self.cli(*FLAGS,expected=2)
        self.assertFalse(self.state.exists() or self.output.exists())
        self.publish(self.time-119)
        self.assertEqual(self.cli(*FLAGS)['validUntil'],self.time+1)

    def test_short_rollover_does_not_allow_replay_of_uncommitted_changes(self):
        self.publish(); self.short_window(f.NOW+30); self.cli(*FLAGS)
        previous = self.saved()
        path = self.quota/('codex-hermes-'+A+'.json')
        value = json.loads(path.read_bytes()); value['limits'][1]['percent'] = .5
        f.private_json(path,value)
        self.repoll(60,expected=2)
        self.assertEqual(previous,self.saved())

    def test_new_batch_needs_every_clock_to_advance(self):
        self.publish(); self.cli(*FLAGS)
        previous = self.saved()
        self.time += 60
        self.publish()
        path = self.quota/('codex-hermes-'+A+'.json')
        value = json.loads(path.read_bytes()); value['limitsFetchedAt'] = f.NOW*1000
        f.private_json(path,value)
        self.short_window(self.time+500)
        self.cli(*FLAGS,expected=2)
        self.assertEqual(previous,self.saved())

    def test_delayed_tick_can_finish_with_no_new_tokens(self):
        self.publish(); self.cli(*FLAGS)
        self.pair(1,0,seconds=240)
        self.pair(0,0,seconds=60,noise=1000)
        self.pair(1,0,seconds=300,noise=-1000)
        samples = json.loads(self.state.read_bytes())['samples']
        self.assertEqual([(s['tokens'],s['points']) for s in samples], [(2000,[2,0])])

    def test_late_repeat_cannot_repair_a_torn_output_except_by_recovery(self):
        self.publish(); self.cli(*FLAGS)
        before = self.saved()
        self.output.unlink()
        self.repoll(180,expected=2)
        self.assertFalse(self.output.exists())
        self.cli(*FLAGS,'--recover')
        self.assertEqual(self.saved(),before)

    def test_joint_fit_uses_only_selected_profiles_and_real_consumer(self):
        self.publish(); self.cli(*FLAGS)
        for step, (a,b) in enumerate(((4,1),(1,4),(3,1),(1,3))):
            self.principal_resets[A] = self.reset + (step % 2)
            prior = self.output.read_bytes()
            record = self.pair(a,b)
            if step < 2:
                self.assertTrue(all(s['estimate'] is None for s in record['accounts']))
        self.assertEqual([x['estimate']['tokensPerQuotaPoint'] for x in record['accounts']], [1000,4000])
        self.assertEqual([x['estimate']['usedWeeklyTokens'] for x in record['accounts']], [19000,156000])
        self.assertNotIn('sources', record)
        source = ui.source_fixture.make_source(self.root/'native','limits')
        staged = ui.stager.render(source,'fixture.calibration')
        self.main, self.panel = staged['Main.qml'], staged['Panel.qml']
        provider = json.loads((self.quota/('codex-hermes-'+A+'.json')).read_text())
        self.assertIn('Weekly tokens ≈ 19000', self.consumer(record,provider,self.time)['text'])
        self.assertNotIn('≈', self.consumer(record,provider,self.time+120)['text'])
        old = self.saved()
        self.output.unlink()
        self.cli(*FLAGS,'--recover',expected=2)  # Missing is not a committed prior output.
        self.output.write_bytes(prior); self.output.chmod(0o600)
        self.cli(*FLAGS,'--recover')
        self.assertEqual(old,self.saved())

    def test_coverage_requires_thirty_minutes_on_each_moving_login_clock(self):
        # The initial feed is 100 s earlier than quota. Three later pairs are
        # aligned, so 1,825 feed seconds represent just 1,725 quota seconds.
        self.publish(self.time - 100); self.cli(*FLAGS)
        for a, b in ((4, 1), (1, 4), (2, 2)):
            record = self.pair(a, b, seconds=575)
        samples = json.loads(self.state.read_bytes())['samples']
        self.assertEqual(sum(x['end']-x['start'] for x in samples), 1825)
        for i in (0, 1):
            self.assertEqual(sum(x['quotaEnd'][i]-x['quotaStart'][i] for x in samples), 1725)
        self.assertEqual([x['reason'] for x in record['accounts']], ['more-observations'] * 2)
        self.assertTrue(all(x['estimate'] is None for x in record['accounts']))
        record = self.pair(1, 3, seconds=300)
        self.assertEqual([x['estimate']['observedSeconds'] for x in record['accounts']], [2025, 2025])
        self.assertEqual([x['estimate']['tokensPerQuotaPoint'] for x in record['accounts']], [1000, 4000])

    def test_repeated_empty_roster_does_not_renew_the_anchor(self):
        self.principals = []
        self.publish(); record = self.cli(*FLAGS)
        self.assertEqual(record['accounts'], [])
        old = self.saved()
        self.time += 60
        self.publish()
        self.cli(*FLAGS)
        self.assertEqual(self.saved(), old)
        self.cli(*FLAGS)
        self.assertEqual(self.saved(), old)

    def test_aliasing_and_noise_are_not_numbers(self):
        self.publish(); self.cli(*FLAGS)
        for _ in range(4):
            record = self.pair(2,2)
        self.assertEqual({x['reason'] for x in record['accounts']}, {'inseparable'})
        self.assertTrue(all(x['estimate'] is None for x in record['accounts']))
        self.pair(1,4)
        record = self.pair(4,1,noise=200000)
        self.assertEqual({x['reason'] for x in record['accounts']}, {'inconsistent'})
        self.assertTrue(all(x['status']=='ambiguous' for x in record['accounts']))

    def test_poll_cadence_does_not_renew_or_hide_damage(self):
        self.publish(); self.cli(*FLAGS)
        old = self.saved()
        for increment in (60,120,240,300):
            self.time = f.NOW+increment
            data = json.loads(self.canonical.read_text())
            data['observedAt'] = f.stamp(self.time)
            f.private_json(self.canonical,data)
            self.cli(*FLAGS)
            self.assertEqual(self.saved(),old)
        self.time = f.NOW + 380
        data['observedAt'] = f.stamp(self.time); f.private_json(self.canonical,data)
        self.cli(*FLAGS,expected=2)
        self.time = f.NOW+300
        (self.quota/('codex-hermes-'+A+'.json')).write_text('{}')
        self.cli(*FLAGS,expected=2)
        self.assertEqual(self.saved(),old)

    def test_missing_reset_and_backfill_are_not_usage(self):
        self.rows = 1050
        self.publish(); self.cli(*FLAGS)
        self.rows = 0
        for n in (0,1,0):
            self.rows = n
            record = self.pair(2,1)
            self.assertEqual(record['accounts'][0]['reason'],'sources-changed')
            self.assertEqual(record['accounts'][0]['sampleCount'],0)
        self.assertEqual(self.pair(1,2)['accounts'][0]['sampleCount'],1)
        self.counter = 2
        self.assertEqual(self.pair(2,1)['accounts'][0]['reason'],'counter-reset')
        self.assertEqual(self.pair(1,2)['accounts'][0]['sampleCount'],1)
        self.principal_resets[B] = self.reset-1000
        record = self.pair(2,1)
        self.assertEqual(record['accounts'][0]['sampleCount'],0)
        self.assertEqual(record['accounts'][0]['reason'],'window-changed')

    def test_early_and_flat_windows_coalesce_without_double_count(self):
        self.publish(); self.cli(*FLAGS)
        self.counter += 600
        self.assertEqual(self.pair(0,0,seconds=300)['accounts'][0]['reason'],'resolution')
        self.pair(2,1,seconds=300,noise=-600)
        self.assertEqual(json.loads(self.state.read_text())['samples'][0]['tokens'],6000)
        self.pair(1,1,seconds=300,skew=40)
        self.assertEqual(self.pair(2,1,seconds=300)['accounts'][0]['sampleCount'],2)
        self.assertEqual(json.loads(self.state.read_text())['samples'][1]['tokens'],11000)
        self.assertEqual(self.pair(0,0,seconds=7300)['accounts'][0]['sampleCount'],0)

    def test_closed_samples_survive_churn_but_are_not_republished_on_change(self):
        self.publish(); self.cli(*FLAGS)
        for a,b in [(4,1),(1,4),(3,1),(1,3)]:
            self.pair(a,b)
        self.rows = 1
        changed = self.pair(1,2)['accounts'][0]
        self.assertEqual((changed['sampleCount'],changed['estimate'],changed['reason']),
                         (4,None,'sources-changed'))
        self.assertIsNone(self.pair()['accounts'][0]['estimate'])
        self.rows = 0
        dropped = self.pair(2,1)['accounts'][0]
        self.assertEqual((dropped['sampleCount'],dropped['estimate']),(4,None))
        stable = self.pair(2,3)['accounts'][0]
        self.assertEqual(stable['sampleCount'],5)
        self.assertEqual(stable['estimate']['tokensPerQuotaPoint'],1000)
        self.assertEqual(stable['estimate']['observedSeconds'],3000)
        self.counter += 2000
        self.pair()
        self.rows = 1
        self.assertEqual(self.pair(1,1)['accounts'][0]['sampleCount'],0)

    def test_repeated_clock_cannot_mask_changed_values(self):
        self.publish(); self.cli(*FLAGS)
        old = self.saved()
        self.second += 1; self.publish()
        self.cli(*FLAGS,expected=2)
        self.assertEqual(old,self.saved())

    def test_changed_roster_and_one_informative_row_are_ambiguous(self):
        self.publish(); self.cli(*FLAGS)
        for a,b in [(2,2),(2,2),(2,2),(7,0)]:
            record = self.pair(a,b)
        self.assertTrue(all(r['reason']=='inseparable' for r in record['accounts']))
        self.principals = [A]
        record = self.pair(1,0)
        self.assertEqual(record['accounts'][0]['reason'],'roster')
        self.principals = [A,B]
        self.assertEqual(self.pair(1,0)['accounts'][0]['sampleCount'],0)

    def test_config_and_scope_are_pinned(self):
        self.publish(); self.cli(*FLAGS)
        original = self.saved()
        self.cli(expected=2)
        for label in ('default','missing','other','../escape'):
            self.cli('--shared-profile',label,expected=2)
        self.time += 600
        self.publish()
        doc = json.loads(self.canonical.read_text())
        doc['profileBindings']['second']='f'*64; f.private_json(self.canonical,doc)
        self.cli(*FLAGS,expected=2)
        self.assertEqual(self.saved(),original)

    def test_only_shared_mode_reads_past_1024_sources(self):
        # publish() writes three sources besides the extra rows.
        for rows,flags,code in ((1021,(),0),(1022,(),2),(1022,FLAGS,0),(4093,FLAGS,0),(4094,FLAGS,2)):
            with self.subTest(sources=rows+3,shared=bool(flags)):
                for path in (self.state,self.output):
                    path.unlink(missing_ok=True)
                self.rows = rows
                self.publish(); self.cli(*flags,expected=code)
                self.assertEqual(self.state.exists(),code == 0)

    def test_reject_invalid_journal_and_mixed_mode(self):
        self.publish(); self.cli(*FLAGS); self.pair(1,2)
        raw = json.loads(self.state.read_bytes())
        for key,bad in [('tokens',True),('points',[0,0]),('points',[2,-1]),('start',self.time)]:
            state = dict(raw,samples=[dict(raw['samples'][0], **{key:bad})]); f.private_json(self.state,state)
            previous = self.saved()
            self.cli(*FLAGS,'--recover',expected=2)
            self.assertEqual(previous,self.saved())
        f.private_json(self.state,raw)
        self.cli('--recover',expected=2)

    def test_render_pins_both_paths_and_explicit_profile(self):
        args=[sys.executable,'-I','-B',str(f.CLI),'--canonical',str(self.root/'successor/canonical.json'),
              '--quota-dir',str(self.quota),'--profile','default','--state',str(self.state),
              '--output',str(self.output),*FLAGS,'--render-service']
        unit = subprocess.check_output(args,text=True)
        self.assertIn('successor/canonical.json',unit)
        self.assertIn('"--shared-profile" "second"',unit)
        self.assertFalse(self.state.exists())


if __name__ == '__main__':
    unittest.main()
