#!/usr/bin/env python3
"""Managed, dormant Cloud successor feed. All sources and destinations are synthetic."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import shlex
import socket
import sqlite3
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
FROZEN_INSTANT = '2026-12-04T14:02:00Z'
NEXT = '2026-12-04T14:03:00Z'
PIN = '--accounting-expected-cloud-series'
CAP = '6442450944'
FILENAMES = ('canonical.json','state.json','history.json','usage.json')
SETTINGS = ('canonical-output','state','history-output','output')


def load_source(path, name):
    spec = importlib.util.spec_from_file_location(name,path)
    assert spec is not None and spec.loader is not None
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


delivery = load_source(ROOT/'tests/hermes-canonical-delivery.py','bound_delivery_fixture')


class BoundFeedDeliveryTests(delivery.f.Fixture):
    def setUp(self):
        for key in ('HOME','HERMES_HOME','XDG_CONFIG_HOME','XDG_STATE_HOME','XDG_RUNTIME_DIR'):
            self.assertIn('/ag-feed-',os.environ[key],'use mandatory private runner')
        self.assertEqual(socket.if_nameindex(),[(1,'lo')],'use a private network namespace')
        super().setUp()
        self.assertTrue(self.home.is_relative_to(self.root))
        delivery.s.SYNTHETIC_ROOTS.add(self.root)
        self.addCleanup(delivery.s.SYNTHETIC_ROOTS.discard,self.root)
        self.archive = self.state/'omarchy/hermes-token-accounting'
        self.successor = self.archive/'successor'
        self.units = self.home/'.config/systemd/user'
        self.service = self.units/'hermes-canonical-feed-successor.service'
        self.timer = self.service.with_suffix('.timer')
        self.bundle = self.home/'.local/share/a-la-carchy'
        self.registry = self.bundle/'managed-files.json'
        self.db = self.root/'successor.sqlite3'

    def manage(self,*options):
        return subprocess.run([sys.executable,'-I','-B',str(ROOT/'extras/agents-clone/manage.py'),
                '--source',str(self.source),'--shell',str(self.shell),'--plugins',str(self.plugins),*options],
                cwd=self.root,env=self.env,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=14)

    def install(self, *, series=None, source=None, dest=None, cap=None, compact=False):
        dest = dest if dest is not None else (self.archive if series is None else self.successor)
        opts = ['--accounting-source',str(source or self.db),'--accounting-profile','default','--accounting-timezone','UTC']
        opts += [value for flag,name in zip(SETTINGS,FILENAMES,strict=True) for value in ('--accounting-'+flag,str(dest/name))]
        if cap is not None: opts += ['--accounting-max-source-bytes',cap]
        if series is not None: opts += [PIN+'='+series]
        if compact: opts += ['--accounting-compact-history']
        return self.manage('--install-accounting-feed',*opts,'local')

    def expect_ok(self, result):
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(self.systemctl_calls(),[])
        self.assertFalse((self.units/'timers.target.wants').exists())
        self.assertFalse((self.units/'default.target.wants').exists())

    def only_same_route(self, expected):
        files=json.loads(self.registry.read_bytes())['files']
        for p in (self.service,self.timer):
            self.assertEqual(files[str(p)],delivery.m.digest(p.read_bytes()))
        argv = delivery.command_from_unit(self.service.read_text())
        self.assertEqual(argv[:4],['/usr/bin/python3','-I','-B',str(self.bundle/'local-router-stats/canonical_feed.py')])
        self.assertEqual(argv.count('--expected-cloud-series'),1)
        self.assertEqual(argv[argv.index('--expected-cloud-series')+1],expected)
        self.assertNotIn('--observed-at',argv)
        self.assertEqual([s for s in self.timer.read_text().splitlines() if s.startswith('Unit=')],['Unit='+self.service.name])
        return argv

    def effective_argv(self, unit, expected):
        support=self.root/'inert-systemd-units'
        support.mkdir(mode=0o700,exist_ok=True)
        for name in ('app.slice','basic.target','shutdown.target','exit.target'):
            (support/name).write_text('[Unit]\nDescription=Inert fixture unit\nDefaultDependencies=no\n')
        Path(self.env['XDG_RUNTIME_DIR']).mkdir(mode=0o700,exist_ok=True)
        env=dict(self.env,SYSTEMD_LOG_LEVEL='debug',SYSTEMD_COLORS='0',SYSTEMD_LOG_TARGET='console',
                 SYSTEMD_UNIT_PATH=f'{unit.parent}:{support}')
        result=subprocess.run(['/usr/bin/systemd-analyze','--user','--generators=no','--man=no','--no-pager',
            'verify',str(unit)],cwd=self.root,env=env,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=12)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        observed=[shlex.split(line.strip().removeprefix('Command Line:')) for line in result.stdout.splitlines()
                  if line.strip().startswith('Command Line:')]
        self.assertEqual(observed,[expected])
        self.assertIn(f'Fragment Path: {unit}',result.stdout)
        return observed[0]

    def test_managed_successor_feed_dormant_and_distinct(self):
        self.expect_ok(self.install())
        legacy_unit = self.units/'hermes-canonical-feed.service'
        legacy_timer = legacy_unit.with_suffix('.timer')
        # Preserve the old feed, its override and archive; the installer is inert.
        saved_override=legacy_unit.with_name(legacy_unit.name+'.d')/'50-existing-ceiling.conf'
        saved_override.parent.mkdir(mode=0o700); saved_override.write_bytes(b'[Service]\n# retained operator override\n')
        self.archive.mkdir(parents=True,mode=0o700)
        for name in FILENAMES: (self.archive/name).write_bytes(b'private archived fixture file\n')
        preserved = {p:p.read_bytes() for p in (legacy_unit,legacy_timer,saved_override,self.shell,*(self.archive/name for name in FILENAMES))}
        expected='2'*64
        self.assertFalse(self.db.exists())
        self.expect_ok(self.install(series=expected,cap=CAP))
        self.assertFalse(self.db.exists()); self.assertFalse(self.successor.exists())
        argv=self.only_same_route(expected)
        self.assertEqual(argv[argv.index('--max-source-bytes')+1],CAP)
        self.assertEqual(argv[argv.index('--source-db')+1],str(self.db))
        self.assertEqual({p:p.read_bytes() for p in preserved},preserved)
        before = delivery.f.tree(self.home)
        self.expect_ok(self.install(series=expected,cap=CAP))
        self.assertEqual(delivery.f.tree(self.home),before)

    def test_managed_successor_refuses_invalid_parameters_before_writes(self):
        self.expect_ok(self.install())
        legacy = delivery.f.tree(self.home)
        for wrong in ('ABCDEF'*10+'ABCD','abc','7'*64+'\nNOT_ALLOWED'):
            with self.subTest(pin=wrong):
                result = self.install(series=wrong)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('invalid accounting Cloud series binding',result.stdout)
                self.assertNotIn('NOT_ALLOWED',result.stdout+result.stderr)
                self.assertEqual(delivery.f.tree(self.home),legacy)
        for dest in (self.archive,self.archive/'unselected'):
            with self.subTest(dest=dest.name):
                result = self.install(series='4'*64,dest=dest)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Cloud series requires the four successor destinations',result.stdout)
                self.assertEqual(delivery.f.tree(self.home),legacy)
        result = self.install(dest=self.successor)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('successor destinations require a Cloud series binding',result.stdout)
        self.assertEqual(delivery.f.tree(self.home),legacy)
        result = self.manage('--install-tools',PIN+'='+'4'*64,'local')
        self.assertEqual(result.returncode,2)
        self.assertIn('accounting options require --install-accounting-feed',result.stderr)
        self.assertFalse(self.service.exists()); self.assertFalse(self.timer.exists())
        self.assertEqual(self.systemctl_calls(),[])
        self.assertEqual(delivery.f.tree(self.home),legacy)

    def test_managed_successor_refuses_route_replacement_or_unowned_units(self):
        pin='3'*64
        self.expect_ok(self.install(series=pin,cap=CAP))
        before=delivery.f.tree(self.home)
        for selection in ({'series':'4'*64,'cap':CAP}, {'series':pin,'source':self.root/'replacement.db','cap':CAP},
                          {'series':pin,'cap':'8589934592'}):
            result=self.install(**selection)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('existing protected unit differs or is unregistered',result.stdout)
            self.assertEqual(delivery.f.tree(self.home),before)
        files=json.loads(self.registry.read_bytes()); files['files'].pop(str(self.timer))
        self.registry.write_text(json.dumps(files)+'\n')
        before=delivery.f.tree(self.home)
        result=self.install(series=pin,cap=CAP)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('existing protected unit differs or is unregistered',result.stdout)
        self.assertEqual(delivery.f.tree(self.home),before)
        self.assertEqual(self.systemctl_calls(),[])

    def test_compact_history_is_chosen_once_for_a_new_successor(self):
        self.expect_ok(self.install())
        before=delivery.f.tree(self.home)
        result=self.install(compact=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('compact history requires a Cloud series binding',result.stdout)
        result=self.manage('--install-tools','--accounting-compact-history','local')
        self.assertEqual(result.returncode,2)
        self.assertIn('accounting options require --install-accounting-feed',result.stderr)
        self.assertEqual(delivery.f.tree(self.home),before)
        pin='3'*64
        self.expect_ok(self.install(series=pin,cap=CAP,compact=True))
        argv=self.only_same_route(pin)
        self.assertEqual(argv[-3:],['--expected-cloud-series',pin,'--compact-history'])
        self.effective_argv(self.service,argv)
        settled=delivery.f.tree(self.home)
        self.expect_ok(self.install(series=pin,cap=CAP,compact=True))
        self.assertEqual(delivery.f.tree(self.home),settled)
        # Without the flag this feed could no longer continue its compact journal.
        result=self.install(series=pin,cap=CAP)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('existing protected unit differs or is unregistered',result.stdout)
        self.assertEqual(delivery.f.tree(self.home),settled)

    def test_managed_successor_does_not_recreate_half_a_pair(self):
        pin='3'*64
        self.expect_ok(self.install(series=pin,cap=CAP))
        self.timer.unlink()
        before=delivery.f.tree(self.home)
        result=self.install(series=pin,cap=CAP)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('existing protected unit differs or is unregistered',result.stdout)
        self.assertEqual(delivery.f.tree(self.home),before)
        self.assertFalse(self.timer.exists())
        self.assertEqual(self.systemctl_calls(),[])

    def test_installed_successor_feed_accepts_only_the_bound_source(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript(delivery.s.SCHEMA)
            conn.execute('UPDATE schema_version SET version=34')
            delivery.s.insert(conn,delivery.s.row(input_tokens=131,output_tokens=0,cache_read_tokens=0,cache_write_tokens=0,
                                                   reasoning_tokens=0,api_call_count=1))
            conn.commit()
        self.db.chmod(0o600)
        info=self.db.stat(); fsid=os.statvfs(self.db).f_fsid
        def digest(xs):
            return delivery.m.digest(json.dumps(xs,sort_keys=True,separators=(',',':')).encode())
        source=digest(['hermes-canonical-source/2',str(self.db),fsid,info.st_ino,info.st_uid,info.st_mode,info.st_nlink])
        binding=digest(['default','UTC',*(str(self.successor/name) for name in FILENAMES)])
        pin=digest(['hermes-cloud-series/1',source,binding]); initial=self.db.read_bytes()
        if self.successor.exists(): self.fail('unexpected pre-existing successor directory')
        self.expect_ok(self.install(series=pin,cap=CAP))
        self.assertEqual(self.db.read_bytes(),initial); self.assertFalse(self.successor.exists())
        argv=self.effective_argv(self.service,self.only_same_route(pin))
        self.successor.mkdir(parents=True,mode=0o700)
        guard=f"""import os, sys
from pathlib import Path

def no_checkout(event, args):
    if event == 'open' and isinstance(args[0],(str,bytes,os.PathLike)):
        path=Path(os.fsdecode(args[0])).absolute()
        if path.is_relative_to({str(ROOT)!r}):
            raise PermissionError('checkout denied')
sys.addaudithook(no_checkout)
try: open({str(ROOT/'extras/agents-clone/manage.py')!r},'rb')
except PermissionError: pass
else: raise AssertionError('checkout guard not exercised')
"""
        def tick(time, desired, *, wrong_source=None):
            argv_tail=argv[4:]
            if wrong_source is not None:
                argv_tail[argv_tail.index('--source-db')+1]=str(wrong_source)
            child=subprocess.run([sys.executable,'-I','-B','-c',guard+delivery.s.GUARD,str(self.root),argv[3],
                                  *argv_tail,'--observed-at',time],cwd=self.root,env=self.env,capture_output=True,text=True,
                                 stdin=subprocess.DEVNULL,timeout=12)
            self.assertEqual(child.returncode,desired,child.stdout+child.stderr)
            if desired: self.assertIn('[E_CLOUD_SERIES]',child.stderr)
            else: self.assertEqual(child.stdout+child.stderr,'')
        tick(FROZEN_INSTANT,0)
        names={name:self.successor/name for name in FILENAMES}
        first={name:json.loads(p.read_bytes()) for name,p in names.items()}
        self.assertTrue(all(doc['cloudSeries']==pin for doc in first.values()))
        self.assertEqual(first['history.json']['coverage']['status'],'baseline-only')
        self.assertEqual(first['history.json']['startedAt'],FROZEN_INSTANT)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute('UPDATE session_model_usage SET input_tokens=input_tokens+11,api_call_count=api_call_count+1')
            conn.commit()
        tick(NEXT,0)
        settled={name:p.read_bytes() for name,p in names.items()}
        history=json.loads(settled['history.json']); self.assertEqual(history['coverage']['observed']['total_tokens'],11)
        self.assertEqual(history['coverage']['observed']['api_call_count'],1)
        self.assertEqual(json.loads(settled['usage.json'])['sources'][0]['windows']['history'],142)
        fake=self.root/'different.sqlite3'; fake.write_bytes(self.db.read_bytes()); fake.chmod(0o600)
        self.assertNotEqual(self.db.stat().st_ino,fake.stat().st_ino)
        tick('2026-12-04T14:04:00Z',2,wrong_source=fake)
        self.assertEqual({name:p.read_bytes() for name,p in names.items()},settled)
        self.assertFalse(any((self.archive/n).exists() for n in FILENAMES))
        self.assertEqual(self.systemctl_calls(),[])
        print('BOUND_MANAGED_PRODUCER='+json.dumps({'outputs':list(FILENAMES),'increment':[11,1],
              'policy':'dormant','installed_no_checkout':True,'wrong_source_exit':2,'unchanged_on_refusal':True,'systemctl_calls':[]},sort_keys=True))


if __name__ == '__main__':
    unittest.main(verbosity=2)
