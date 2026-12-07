"""Installed LocalSearch review in the disposable offline capsule only.

The legacy writer runs with the existing synthetic package/service fixture.
Filesystem observations are real. No systemd user manager or indexer runs.
"""
import copy
import json
import os
from pathlib import Path
import runpy
import subprocess as sp
import sys
import tempfile
from typing import Any

UNITS = ('localsearch-3.service', 'localsearch-control-3.service')
DENIED = Path('/scratch/unexpected-indexing-command')
SENTINEL = 'synthetic-index-private-never-show'


def snapshot(home):
    result = {}
    for path in home.rglob('*'):
        tags = path.lstat()
        value = (os.readlink(path) if path.is_symlink() else
                 path.read_bytes() if path.is_file() else None)
        result[path.relative_to(home)] = (tags.st_ino, tags.st_mode, tags.st_uid,
                                          tags.st_nlink, tags.st_mtime_ns, tags.st_ctime_ns, value)
    return result


def checked(fx: Any, cli):
    before = snapshot(fx.home)
    # Use the controlled absolute/PATH binaries, not the legacy mock state
    # machine. Either kind of dispatch by the review would leave a marker.
    env = dict(fx.env, PATH='/usr/bin:/bin')
    p = sp.run([cli, 'indexing', 'review'], env=env, cwd=fx.home,
               capture_output=True, text=True, stdin=sp.DEVNULL, timeout=8)
    assert snapshot(fx.home) == before and not DENIED.exists(), 'review mutated fixture or ran a command'
    assert str(fx.home) not in p.stdout + p.stderr and SENTINEL not in p.stdout + p.stderr
    return p


def report(fx, cli):
    p = checked(fx, cli)
    assert p.returncode == 0 and not p.stderr, ('installed-indexing-review', p.returncode, p.stderr)
    assert 'Running service state and overrides were not checked.' in p.stdout
    assert 'Nothing changed.' in p.stdout
    return p.stdout


def refused(fx, cli):
    p = checked(fx, cli)
    assert p.returncode == 1 and not p.stdout and 'journal' in p.stderr.lower(), p


def run(fx, cli):
    journal = Path(fx.env['XDG_STATE_HOME']) / 'a-la-carchy/privacy/indexing.json'
    index = fx.home / '.cache/localsearch-fixture/index'
    index.parent.mkdir(parents=True)
    index.write_text(SENTINEL, encoding='utf-8')
    assert not journal.exists()
    fx.runctl('indexing', 'stop')
    first, second = (fx.mask_path(name) for name in UNITS)
    assert first.readlink() == second.readlink() == Path('/dev/null')
    applied = journal.read_bytes()
    saved = json.loads(applied)
    assert saved['phase'] == 'applied' and 'resume' not in saved
    assert [r['original'] for r in saved['items']] == [
        {'unit': 'static', 'active': 'active'}, {'unit': 'static', 'active': 'inactive'}]

    out = report(fx, cli)
    assert 'Journal phase: applied' in out
    assert 'localsearch-3.service\n    Saved original: static, active' in out
    assert 'localsearch-control-3.service\n    Saved original: static, inactive' in out
    assert out.count('User mask: exact /dev/null link present') == 2

    # Produce the real legacy journal for an interrupted unmask/start, with
    # simulated systemctl state. The review must not claim safe resumption.
    fx.change(fail=['systemctl', '--user', 'start', UNITS[0]])
    fx.runctl('indexing', 'restore', success=False)
    partial = journal.read_bytes()
    interrupted = json.loads(partial)
    assert interrupted['phase'] == 'failed' and interrupted['resume']['id'] == 'indexing:' + UNITS[0]
    assert not first.is_symlink() and second.is_symlink()
    out = report(fx, cli)
    assert 'Journal phase: failed' in out
    assert 'Interrupted Restore checkpoint recorded for localsearch-3.service.' in out
    assert out.count('User mask: absent at the fixed path') == 1
    assert out.count('User mask: exact /dev/null link present') == 1
    assert not any(str(n) in out for n in interrupted['resume']['parent'][:4] if n >= 100000)
    journal.write_text(json.dumps({**interrupted, 'phase': 'changing'}), encoding='utf-8')
    changing = report(fx, cli)
    assert 'Restore checkpoint recorded for localsearch-3.service.' in changing
    assert 'Interrupted Restore' not in changing

    for change in ('tagged-phase', 'tagged-unit', 'tagged-activity',
                   'reversed', 'extra-item', 'masked-active', 'wrong-target', 'foreign-layout',
                   'record-array', 'state-array', 'unknown-field', 'resume-null', 'resume-array',
                   'resume-owner', 'resume-phase', 'resume-parent', 'duplicate'):
        data = copy.deepcopy(interrupted)
        if change == 'tagged-phase':
            data['phase'] = {'failed': None}
        elif change == 'tagged-unit':
            data['items'][0]['original']['unit'] = {'static': None}
        elif change == 'tagged-activity':
            data['items'][1]['original']['active'] = {'inactive': None}
        elif change == 'reversed':
            data['items'].reverse()
        elif change == 'extra-item':
            data['items'].append(data['items'][0])
        elif change == 'masked-active':
            data['items'][0]['original']['unit'] = 'masked'
        elif change == 'wrong-target':
            data['items'][1]['target']['unit'] = 'static'
        elif change == 'foreign-layout':
            data['context']['roots']['config'] = 'other-config'
        elif change == 'record-array':
            data['items'][0] = list(data['items'][0].values())
        elif change == 'state-array':
            data['items'][1]['original'] = ['static', 'inactive']
        elif change == 'unknown-field':
            data['payload'] = SENTINEL
        elif change == 'resume-null':
            data['resume'] = None
        elif change == 'resume-array':
            data['resume'] = list(data['resume'].values())
        elif change == 'resume-owner':
            data['resume']['id'] = 'indexing:' + UNITS[1]
        elif change == 'resume-phase':
            data['phase'] = 'applied'
        elif change == 'resume-parent':
            data['resume']['parent'][6] += 1
        raw = json.dumps(data).encode()
        if change == 'duplicate':
            raw = b'{"version": 1,' + raw[1:]
        journal.write_bytes(raw)
        try:
            refused(fx, cli)
        except AssertionError as exc:
            raise AssertionError(f'indexing journal did not refuse {change}') from exc

    journal.unlink()
    journal.symlink_to(index)
    refused(fx, cli)
    journal.unlink()
    journal.write_bytes(partial)
    for kind in ('wrong-link', 'prefix-only', 'regular', 'fifo', 'hardlinked'):
        alias = first.with_name('alias.service')
        if kind == 'wrong-link':
            first.symlink_to(index)
        elif kind == 'prefix-only':
            first.symlink_to('/dev/null-extra')
        elif kind == 'regular':
            first.write_text(SENTINEL)
        elif kind == 'fifo':
            os.mkfifo(first)
        else:
            first.symlink_to('/dev/null')
            os.link(first, alias, follow_symlinks=False)
        out = report(fx, cli)
        assert out.count('User mask: different entry; not a verified mask') == 1
        first.unlink()
        if kind == 'hardlinked':
            alias.unlink()
    parent = first.parent
    parent.chmod(0o777)
    assert report(fx, cli).count('User mask: could not inspect safely') == 2
    parent.chmod(0o700)
    other = parent.with_name('different-user-dir')
    parent.rename(other)
    parent.symlink_to(other)
    assert report(fx, cli).count('User mask: could not inspect safely') == 2
    parent.unlink()
    other.rename(parent)
    journal.unlink()
    out = report(fx, cli)
    assert 'No legacy indexing journal found.' in out
    assert 'Saved original:' not in out and out.count('User mask: exact /dev/null link present') == 1
    assert not journal.exists() and index.read_text() == SENTINEL
    print('fixture: installed indexing review accepted legacy applied and interrupted journals')
    print('fixture: malformed journals and unsafe masks distinguished without service calls or writes')


def main(cli):
    assert cli == '/scratch/install/bin/a-la-carchy'
    assert Path('/scratch').is_mount() and os.environ['TMPDIR'] == '/scratch' and os.getuid() != 0
    assert all(Path(p).is_mount() and os.statvfs(p).f_flag & os.ST_RDONLY
               for p in ('/work', '/usr/bin', '/usr/bin/systemctl', '/usr/bin/xdg-mime'))
    assert 'DBUS_SESSION_BUS_ADDRESS' not in os.environ and not Path('/run/dbus/system_bus_socket').exists()
    for program in ('/usr/bin/systemctl', '/usr/bin/xdg-mime'):
        probe = sp.run([program], env={'PATH': '/usr/bin'}, capture_output=True, timeout=5)
        assert probe.returncode == 97 and DENIED.is_file()
        DENIED.unlink()
    fixture = runpy.run_path('/work/tests/privacy.py')['Privacy']()
    try:
        fixture.setUp()
        run(fixture, cli)
    finally:
        fixture.doCleanups()


if __name__ == '__main__':
    main(*sys.argv[1:])
