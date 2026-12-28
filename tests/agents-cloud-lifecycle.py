#!/usr/bin/env python3
"""Explicit Cloud cutover and rollback through the actual managed entry points."""
from contextlib import closing
from datetime import datetime
import importlib.util
import inspect
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bound_delivery',Path(__file__).with_name('agents-bound-feed-delivery.py'))
assert spec is not None and spec.loader is not None
bound = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bound)
BASE, NEXT = bound.FROZEN_INSTANT,bound.NEXT
ZERO = '2026-12-04T14:02:30Z'
DAY = BASE[:10]
ROUTE_KEY = 'alaCarchyCloudRoute'


class CloudLifecycleTests(bound.BoundFeedDeliveryTests):
    def setUp(self):
        super().setUp()
        # The fixture feed runs in UTC; Cloud and Local days only join when the host clock agrees.
        self.env['TZ']='UTC'
        self.local_state=self.state/'omarchy/local-router'
        self.local_db=self.local_state/'tokens.sqlite3'
        self.rollup=self.local_record.with_name('successor')/'unified_daily.json'
        self.manager=self.bundle/'agents-clone/manage.py'

    def installed(self,*options):
        control=f"""import sys, runpy
from pathlib import Path

def no_checkout(event, args):
    if event == 'open' and args and isinstance(args[0], str) and Path(args[0]).is_relative_to({str(ROOT)!r}):
        raise PermissionError('repository fallback denied')
sys.addaudithook(no_checkout)
try: open({str(ROOT/'extras/agents-clone/manage.py')!r},'rb')
except PermissionError: pass
else: raise AssertionError('repository refusal not exercised')
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')
"""
        return subprocess.run([sys.executable,'-I','-B','-c',control,str(self.manager),'--source',str(self.source),
            '--shell',str(self.shell),'--plugins',str(self.plugins),*options],cwd=self.root,env=self.env,
            capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=16)

    def make_feed(self, *, compact=False, sources=1):
        s=bound.delivery.s
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript(s.SCHEMA)
            conn.execute('UPDATE schema_version SET version=34')
            for i in range(sources):
                named={} if i==0 else {'session_id':f'PRIVATE_COMPACT_{i}'}
                s.insert(conn,s.row(input_tokens=131,output_tokens=0,cache_read_tokens=0,cache_write_tokens=0,reasoning_tokens=0,**named))
            conn.commit()
        self.db.chmod(0o600)
        def digest(xs):
            return bound.delivery.m.digest(json.dumps(xs,sort_keys=True,separators=(',',':')).encode())
        binding=digest(['default','UTC',*(str(self.successor/name) for name in bound.FILENAMES)])
        series=digest(['hermes-cloud-series/1',s.stable_identity(self.db)['digest'],binding])
        self.expect_ok(self.install(series=series,cap=bound.CAP,compact=compact))
        argv=self.effective_argv(self.service,self.only_same_route(series))
        self.expect_ok(self.installed('--enable','local'))
        self.successor.mkdir(parents=True,mode=0o700)
        return series, argv

    def child(self, script, argv, *, clock=None, exits=0):
        controlled=''
        if clock is not None:
            now=datetime.fromisoformat(clock).timestamp()
            controlled=f'import time\ntime.time = lambda: {now!r}\n'
        guard=controlled+bound.delivery.s.GUARD
        result=subprocess.run([sys.executable,'-I','-B','-c',guard,str(self.root),str(script),*argv],cwd=self.root,
            env=self.env,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=16)
        self.assertEqual(result.returncode,exits,result.stdout+result.stderr)
        self.assertEqual(result.stdout+result.stderr,'')

    def tick(self, feed, when):
        self.child(feed[3],[*feed[4:],'--observed-at',when])

    def snapshot(self):
        return bound.delivery.f.tree(self.home)

    def refused_without_effects(self, options, why):
        before=self.snapshot(); calls=self.systemctl_calls()
        child=self.installed(*options)
        self.assertNotEqual(child.returncode,0,child.stdout+child.stderr)
        self.assertIn(why,child.stdout+child.stderr)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.systemctl_calls(),calls)

    def read_route(self):
        return json.loads((self.clone/'manifest.json').read_bytes())['omarchy'].get(ROUTE_KEY)

    def assert_bound(self, pin, start):
        self.assertEqual(self.read_route(),{'series':pin,'startedAt':start})
        self.expect_ok(self.installed('--check-enabled','local'))
        self.assertIn(f'\nEnvironment="XDG_STATE_HOME={self.state}"\n',self.unit.read_text())
        hashes=json.loads(self.registry.read_bytes())['files']
        for p in (self.unit,self.local_collector,self.clone/'manifest.json',self.clone/'Main.qml',self.clone/'History.js'):
            self.assertEqual(hashes[str(p)],bound.delivery.m.digest(p.read_bytes()))
        main=(self.clone/'Main.qml').read_text()
        for text in ('/omarchy/hermes-token-accounting/successor/history.json',
                     '/omarchy/hermes-token-accounting/successor/usage.json',
                     '/omarchy/local-router/agents/successor/unified_daily.json',
                     '/omarchy/local-router/agents/local.json',
                     f'History.parseHistory(text(), "{pin}")',f'History.parseRollup(content, "{pin}")'):
            self.assertEqual(main.count(text),1,text)
        expect=['/usr/bin/python3','-I','-B',str(self.local_collector),'--run','--state-dir',str(self.local_state),
                '--output',str(self.local_record),'--hermes-history',str(self.successor/'history.json'),
                '--rollup-output',str(self.rollup),'--cloud-epoch',start,'--expected-cloud-series',pin]
        return self.effective_argv(self.unit,expect)

    def roll(self, collector, when, expected):
        self.child(collector[3],['--render-only',*collector[5:]],clock=when)
        doc=json.loads(self.rollup.read_bytes())
        self.assertEqual(doc['cloudSeries'],self.read_route()['series'])
        day=doc['days'][DAY]
        cloud=(sum(row['total_tokens'] for row in day['byProvider'].values())
               if day['coverage']['cloud'] is not None else None)
        local=(sum(row['total_tokens'] for row in day['byModel'].values())
               if day['coverage']['local'] is not None else None)
        self.assertEqual([cloud,local,day['total']],expected)
        return day

    def test_switch_rollback_and_reenter_through_installed_manager(self):
        pin,feed=self.make_feed()
        shell=self.shell.read_bytes()
        archived={self.archive/n:b'archived fixture product\n' for n in bound.FILENAMES}
        archived[self.rollup.parent.parent/'unified_daily.json']=b'archived rollup fixture\n'
        for p,data in archived.items(): p.write_bytes(data)
        legacy_unit=self.unit.read_bytes()
        legacy_main=(self.clone/'Main.qml').read_bytes()
        ledger_type=runpy.run_path(str(self.local_collector))['Ledger']
        times=[datetime.fromisoformat(x).timestamp() for x in ('2026-12-04T13:58:00Z','2026-12-04T13:59:00Z')]
        ledger=ledger_type(self.local_db)
        try:
            self.assertEqual(ledger.observe('fixture-model','same-worker',(100,10),times[0]),(0,0))
            self.assertEqual(ledger.observe('fixture-model','same-worker',(109,10),times[1]),(9,0))
        finally:
            ledger.db.close()
        local_inode=self.local_db.stat().st_ino
        def local_rows():
            with closing(sqlite3.connect(self.local_db.as_uri()+'?mode=ro',uri=True)) as db:
                return db.execute('SELECT * FROM daily ORDER BY 1,2').fetchall()
        rows=local_rows()
        self.assertTrue(rows)
        self.tick(feed,BASE)
        start=json.loads((self.successor/'history.json').read_bytes())['startedAt']
        self.assertEqual(start,BASE)
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,start,'local'))
        collector=self.assert_bound(pin,start)
        self.roll(collector,BASE,[None,9,9])
        self.tick(feed,ZERO)
        self.roll(collector,ZERO,[0,9,9])
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('UPDATE session_model_usage SET input_tokens=input_tokens+11,api_call_count=api_call_count+1'); db.commit()
        self.tick(feed,NEXT)
        self.roll(collector,NEXT,[11,9,20])
        self.assertEqual(self.local_db.stat().st_ino,local_inode)
        self.assertEqual(local_rows(),rows)
        guarded={**archived, self.service:self.service.read_bytes(),self.timer:self.timer.read_bytes(),
                 self.shell:shell,self.rollup:self.rollup.read_bytes(),
                 **{self.successor/n:(self.successor/n).read_bytes() for n in bound.FILENAMES}}
        for (mode,feature) in (('--enable','local'),('--enable','grok'),('--disable','local'),('--disable','grok'),
                               ('--upgrade','local'),('--install-tools','local')):
            with self.subTest(operation=(mode,feature)):
                self.refused_without_effects((mode,feature),'explicit Cloud rollback or upgrade required')
        broken=self.unit.read_bytes()
        self.unit.write_bytes(legacy_unit)
        result=self.installed('--check-enabled','local')
        self.assertEqual(result.returncode,1)
        self.unit.write_bytes(broken)
        self.expect_ok(self.installed('--upgrade','--cloud-legacy','local'))
        self.assertIsNone(self.read_route())
        self.assertEqual(self.unit.read_bytes(),legacy_unit)
        self.assertEqual((self.clone/'Main.qml').read_bytes(),legacy_main)
        self.expect_ok(self.installed('--check-enabled','local'))
        self.assertEqual({p:p.read_bytes() for p in guarded},guarded)
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,start,'local'))
        self.assertEqual(self.assert_bound(pin,start),collector)
        self.assertEqual({p:p.read_bytes() for p in guarded},guarded)
        self.assertEqual(self.local_db.stat().st_ino,local_inode); self.assertEqual(local_rows(),rows)
        print('MANAGED_LIFECYCLE='+json.dumps({'rollups':[[None,9,9],[0,9,9],[11,9,20]],'rollback':True,
              'reentry':True,'systemctl_calls':[],'local_rows_retained':len(rows),'native_unit_vectors':2},sort_keys=True),flush=True)

    def test_compact_successor_switches_rolls_back_and_reenters_above_the_ordinary_limit(self):
        pin,feed=self.make_feed(compact=True,sources=1100)
        self.assertEqual(feed[-1],'--compact-history')
        self.tick(feed,BASE); self.tick(feed,NEXT)
        state=json.loads((self.successor/'state.json').read_bytes())
        self.assertEqual((state['schemaVersion'],len(state['sources'])),(2,1100))
        guarded={p:p.read_bytes() for p in (self.service,self.timer,self.shell,*(self.successor/n for n in bound.FILENAMES))}
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,BASE,'local'))
        bound_unit=self.assert_bound(pin,BASE)
        self.expect_ok(self.installed('--upgrade','--cloud-legacy','local'))
        self.assertIsNone(self.read_route()); self.expect_ok(self.installed('--check-enabled','local'))
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,BASE,'local'))
        self.assertEqual(self.assert_bound(pin,BASE),bound_unit)
        # A manual edit is not a switch back to ordinary storage.
        self.service.write_bytes(guarded[self.service].replace(b' "--compact-history"',b''))
        self.assertEqual(self.installed('--check-enabled','local').returncode,1)
        self.service.write_bytes(guarded[self.service])
        self.expect_ok(self.installed('--check-enabled','local'))
        self.assertEqual({p:p.read_bytes() for p in guarded},guarded)

    def test_compact_journal_refuses_a_unit_that_cannot_continue_it(self):
        pin,feed=self.make_feed(compact=True); self.tick(feed,BASE)
        unit=self.service.read_text(); flag=' "--compact-history"'
        self.assertEqual(unit.count(flag),1)
        def register(text):
            self.service.write_text(text); doc=json.loads(self.registry.read_bytes())
            doc['files'][str(self.service)]=bound.delivery.m.digest(text.encode()); self.registry.write_text(json.dumps(doc)+'\n')
        select=('--upgrade','--cloud-successor',pin,BASE,'local')
        register(unit.replace(flag,''))
        self.refused_without_effects(select,'managed successor baseline does not match')
        for text in (unit.replace(flag,flag*2),unit.replace(' "--expected-cloud-series"',flag+' "--expected-cloud-series"').replace(flag+'\n','\n')):
            register(text)
            self.refused_without_effects(select,'managed successor feed does not match')
        register(unit)
        self.expect_ok(self.installed(*select)); self.assert_bound(pin,BASE)

    def test_selection_requires_registered_feed_and_matching_baseline(self):
        pin,feed=self.make_feed()
        self.refused_without_effects(('--upgrade','--cloud-successor',pin,BASE,'local'),'managed successor baseline does not match')
        self.tick(feed,BASE)
        self.refused_without_effects(('--upgrade','--cloud-successor',pin,NEXT,'local'),'managed successor baseline does not match')
        self.refused_without_effects(('--upgrade','--cloud-successor','1'*64,BASE,'local'),'managed successor feed does not match')
        result=self.installed('--enable','--cloud-successor',pin,BASE,'local')
        self.assertEqual(result.returncode,2)
        self.assertIn('Cloud reader selection requires --upgrade local',result.stderr)
        raw=self.timer.read_bytes()
        self.timer.write_bytes(raw+b'# unregistered change\n')
        self.refused_without_effects(('--upgrade','--cloud-successor',pin,BASE,'local'),'managed successor feed does not match')
        self.timer.write_bytes(raw)
        history=self.successor/'history.json'
        original=history.read_bytes(); doc=json.loads(original); doc['cloudSeries']='1'*64
        history.write_text(json.dumps(doc))
        self.refused_without_effects(('--upgrade','--cloud-successor',pin,BASE,'local'),'managed successor baseline does not match')
        history.write_bytes(original)
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,BASE,'local'))
        self.assert_bound(pin,BASE)

    def test_grok_disable_cannot_strand_bound_local_on_native_upgrade(self):
        pin,feed=self.make_feed(); self.tick(feed,BASE)
        self.expect_ok(self.installed('--enable','grok'))
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,BASE,'local'))
        local={p:p.read_bytes() for p in (self.unit,self.local_record,self.local_db,self.clone/'Main.qml',self.service,self.timer)}
        self.source=self.source.with_name('replacement-agents')
        bound.delivery.f.agents_fixture.make_source(self.source,'limits')
        self.refused_without_effects(('--upgrade','--cloud-legacy','local'),'upgrade would drop an enabled feature')
        self.expect_ok(self.installed('--disable','grok'))
        self.expect_ok(self.installed('--check-disabled','grok'))
        self.expect_ok(self.installed('--check-enabled','local'))
        self.assertEqual({p:p.read_bytes() for p in local},local)
        self.assertEqual(self.read_route(),{'series':pin,'startedAt':BASE})
        self.expect_ok(self.installed('--upgrade','--cloud-legacy','local'))
        self.assertIsNone(self.read_route())
        self.expect_ok(self.installed('--check-enabled','local'))

    def test_legacy_rollback_does_not_depend_on_the_successor_producer(self):
        pin,feed=self.make_feed(); self.tick(feed,BASE)
        self.expect_ok(self.installed('--upgrade','--cloud-successor',pin,BASE,'local'))
        override=self.service.with_name(self.service.name+'.d')/'99-unqualified.conf'
        override.parent.mkdir(); override.write_bytes(b'[Service]\n# unqualified fixture override\n')
        data={p:p.read_bytes() for p in (self.service,self.timer,override,*(self.successor/n for n in bound.FILENAMES))}
        self.expect_ok(self.installed('--upgrade','--cloud-legacy','local'))
        self.assertEqual({p:p.read_bytes() for p in data},data)
        self.assertIsNone(self.read_route())
        self.expect_ok(self.installed('--check-enabled','local'))
        self.refused_without_effects(('--upgrade','--cloud-successor',pin,BASE,'local'),'managed successor feed does not match')

    def test_failed_bound_registration_restores_previous_owned_bytes(self):
        pin,feed=self.make_feed(); self.tick(feed,BASE)
        driver=bound.load_source(self.bundle/'agents-clone/upgrade.py','managed_bound_rollback')
        self.assertIn('cloud_route',inspect.signature(driver.upgrade).parameters)
        with patch.dict(os.environ,self.env,clear=True):
            paths=driver.manage.Paths(SimpleNamespace(source=self.source,shell=self.shell,plugins=self.plugins))
            args={'series':pin,'startedAt':BASE}
            paths_to_save=(self.shell,self.registry,self.unit,self.local_collector,self.service,self.timer)
            before={p:(p.read_bytes(),p.stat().st_mode) for p in paths_to_save}
            old=bound.delivery.f.tree(self.clone)
            atomic=driver.manage.atomic_write; writes=[]
            def fail_registry(path,data,mode):
                writes.append(path)
                if path==self.registry: raise OSError('synthetic registration failure')
                return atomic(path,data,mode)
            with patch.object(driver.manage,'atomic_write',side_effect=fail_registry):
                with self.assertRaisesRegex(driver.manage.Refused,'upgrade refused/rolled back'):
                    driver.upgrade(paths,cloud_route=args)
            self.assertIn(self.unit,writes); self.assertIn(self.registry,writes)
            self.assertEqual({p:(p.read_bytes(),p.stat().st_mode) for p in paths_to_save},before)
            self.assertEqual(bound.delivery.f.tree(self.clone),old)
            self.assertTrue(any((self.bundle/'agents-upgrade-backups').glob('upgrade-*')))
        self.assertEqual(self.systemctl_calls(),[])


if __name__ == '__main__':
    unittest.main(verbosity=2)
