"""Exercise an installed pair against two private inventories; see native/README.md."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


CATALOG = '3bb4045950d5d7d476295912c3ee306acb59a776'


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def package(db, name):
    put(db / f'{name}-1-1/desc', f'%NAME%\n{name}\n\n%VERSION%\n1-1\n\n%ARCH%\nx86_64\n\n')


def contents(root):
    return {p.relative_to(root): (p.lstat().st_mode, p.lstat().st_ino,
                                  p.read_bytes() if p.is_file() else None)
            for p in root.rglob('*')}


def watch(files):
    # An unchanged history file does not prove the scanner never opened it.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0, ctypes.get_errno()
    for path in files:
        assert libc.inotify_add_watch(fd, os.fsencode(path), 0x20) >= 0  # IN_OPEN
        with path.open('rb'):
            pass
        assert os.read(fd, 4096), 'control open was not observed'
    return fd


def check(args, tmp):
    home, db, art = tmp / 'home', tmp / 'db', tmp / 'frames'
    art.mkdir()
    conf = put(tmp / 'pacman.conf', '[options]\nArchitecture = auto\n')
    put(db / 'ALPM_DB_VERSION', '9\n')
    package(db, 'folio')
    settings = put(home / '.config/omarchy/shell.json', '{"disabledPlugins":[]}')
    folio = put(home / '.config/folio/privacy.json', '{"recordRecents":false}')
    history = [put(home / name, 'fixture-not-for-display') for name in (
        '.local/state/omarchy/clipboard-history.json', '.local/share/recently-used.xbel',
        '.local/state/a-la-carchy/privacy/recent.json')]
    apps = home / '.local/share/applications'
    apps.mkdir()
    stock = {p.stem: p.read_bytes() for p in (args.omarchy / 'applications').glob('*.desktop')
             if re.search(rb'^Exec=omarchy-(launch-webapp|webapp-handler)', p.read_bytes(), re.M)}
    assert len(stock) == 16 and {'HEY', 'Zoom', 'ChatGPT'} <= stock.keys()
    for name, data in stock.items():
        (apps / (name + '.desktop')).write_bytes(data)
    script = (args.omarchy / 'bin/omarchy-remove-preinstalls').read_text()
    packages = script.split('omarchy-pkg-drop', 1)[1].split('\nfi')[0].replace('\\', ' ').split()
    assert len(packages) == 12
    cli = '/app/bin/a-la-carchy'
    gui = cli + '-review'
    run = ['bwrap', '--unshare-all', '--die-with-parent', '--clearenv', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/lib', '/lib',
           '--ro-bind', '/etc/fonts', '/etc/fonts', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
           '--setenv', 'PATH', '/usr/bin', '--setenv', 'HOME', '/home/test', '--setenv', 'TMPDIR', '/tmp',
           '--setenv', 'LC_ALL', 'C.UTF-8', '--ro-bind', conf, '/etc/pacman.conf',
           '--ro-bind', db, '/var/lib/pacman/local', '--chdir', '/home/test']
    for exe in (cli, gui):
        run.extend(['--ro-bind', args.prefix / 'bin' / Path(exe).name, exe])

    def scan(baseline=None):
        cmd = run + ['--bind', home, '/home/test', cli, 'review']
        if baseline is not None:
            cmd.append('--compare')
        out = subprocess.run(cmd, input=baseline or b'', capture_output=True, check=True, timeout=15)
        assert not out.stderr and len(out.stdout) <= 65536
        assert b'fixture-not-for-display' not in out.stdout and b'https://' not in out.stdout
        report = json.loads(out.stdout)
        assert report['schema'] == 1 and report['catalog'] == CATALOG
        rows = {v['id']: v for v in report['rows']}
        assert len(rows) == len(report['rows']) == 48
        assert [k for k, r in rows.items() if r['section'] == 'Preinstalls'] == ['package.' + n for n in packages]
        return out.stdout, rows

    before = contents(home)
    fd = watch(history)
    try:
        baseline, initial = scan()
        assert initial['package.folio']['value'] == 'Installed'
        assert initial['package.omacut']['value'] == 'Absent'
        assert {r['label'] for r in initial.values() if r['value'] == 'Matches stock'} == stock.keys()
        package(db, 'omacut')
        custom = apps / 'ChatGPT.desktop'
        # Only the test may change these bytes. Preserve the original identity,
        # mode and every other path in the expected post-scan tree.
        for path, data in (
            (settings, b'{"disabledPlugins":["omarchy.clipboard"]}'),
            (folio, b'{"recordRecents":true}'),
            (custom, stock['ChatGPT'].replace(b'chatgpt.com', b'fixture-not-for-display.invalid')),
        ):
            key = path.relative_to(home)
            assert path.read_bytes() == before[key][2]
            path.write_bytes(data)
            before[key] = (*before[key][:2], data)
        current, _ = scan()
        delta, rows = scan(baseline)
        expected = {'package.omacut': ('Absent', 'Installed'), 'folio.record': ('Off', 'On'),
                    'clipboard.policy': ('Not disabled', 'Disabled'),
                    'launcher.chatgpt': ('Matches stock', 'Different')}
        assert {k: (r['before'], r['value']) for k, r in rows.items() if r['change'] == 'Changed'} == expected
        assert scan(baseline)[0] == delta
        assert all(r['change'] == 'Unchanged' for r in scan(current)[1].values())
        # A regular redirected file is intentional: the Qt app must not wait on a pipe.
        saved = tmp / 'before.json'
        saved.write_bytes(baseline)
        view = run + ['--ro-bind', home, '/home/test', '--bind', art, '/frames',
                      '--setenv', 'QT_QPA_PLATFORM', 'offscreen', '--setenv', 'QT_QUICK_BACKEND', 'software',
                      '--setenv', 'OMARCHY_LOOK_SCREENSHOT', '/frames/review.png',
                      '--setenv', 'OMARCHY_LOOK_KEYS', 'C', '--setenv', 'OMARCHY_LOOK_DELAY_MS', '650']
        with saved.open('rb') as stream:
            window = subprocess.run(view + [gui, '--compare'], stdin=stream, capture_output=True,
                                    check=True, timeout=18)
        assert not window.stderr, window.stderr
        frame = (art / 'review.png').read_bytes()
        assert frame.startswith(b'\x89PNG\r\n\x1a\n') and saved.read_bytes() == baseline
        try:
            os.read(fd, 4096)
        except BlockingIOError:
            pass
        else:
            raise AssertionError('scanner opened a history file or journal')
    finally:
        os.close(fd)
    assert contents(home) == before, 'review changed the private home'
    if args.picture:
        with args.picture.open('xb') as target:
            target.write(frame)
    print(f'{len(rows)} checks, {len(expected)} changes, unchanged repeat, no history opens; installed window rendered.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path, help='private CMake install prefix')
    parser.add_argument('omarchy', type=Path, help='extracted Omarchy catalog reference')
    parser.add_argument('--picture', type=Path, help='retain the offscreen comparison in a new PNG')
    if not __debug__ or not os.getuid():
        parser.error('run as a regular user with assertions enabled')
    with tempfile.TemporaryDirectory() as work:
        check(parser.parse_args(), Path(work))
