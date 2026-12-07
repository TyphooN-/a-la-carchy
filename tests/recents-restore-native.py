"""Installed GNOME/GTK Stop/Restore against a private bus and legacy journals."""
import fcntl
import json
from pathlib import Path
import runpy
from typing import Any

FIXTURE: dict[str, Any] = runpy.run_path('/work/tests/thumbnail-restore-native.py')
HOME: Path = FIXTURE['HOME']
BIN: str = FIXTURE['BIN']
MIME: Path = FIXTURE['MIME']
WRITES: Path = FIXTURE['WRITES']
NOOP: Path = FIXTURE['NOOP']
JOURNAL = HOME / '.local/state/a-la-carchy/privacy/recent.json'
LOCK = JOURNAL.with_name('operation.lock')
GTK3 = HOME / '.config/gtk-3.0/settings.ini'
GTK4 = HOME / '.config/gtk-4.0/settings.ini'
HISTORY = HOME / '.local/share/recently-used.xbel'
SENTINEL = b'private-fixture-marker-never-in-output'
ORIGINAL = b'# ' + SENTINEL + b'\n[Settings]\ngtk-recent-files-enabled=true\n[Other]\nother=value'
MANUAL = b'# newer user modification\n'
SCHEMA = 'org.gnome.desktop.privacy'
KEY = 'remember-recent-files'
DCONF = '/org/gnome/desktop/privacy/remember-recent-files'


def cmd(env, *argv, status=0):
    return FIXTURE['command'](env, *argv, status=status).stdout


def state(env):
    return (cmd(env, '/usr/bin/dconf', 'read', DCONF),
            cmd(env, '/fixture/gsettings-real', 'get', SCHEMA, KEY))


def set_true(env):
    cmd(env, '/fixture/gsettings-real', 'set', SCHEMA, KEY, 'true')


def stamp(p):
    return FIXTURE['stamp'](p)


def restore(env, **kwargs):
    out = FIXTURE['installed'](env, args=('recents', 'restore'), preview=b'GNOME:', **kwargs)
    assert SENTINEL not in out
    return out


def setup(env):
    assert Path('/usr/share/glib-2.0/schemas').is_mount()
    GTK3.parent.mkdir(mode=0o700, parents=True)
    GTK3.write_bytes(ORIGINAL)
    GTK3.chmod(0o640)
    HISTORY.parent.mkdir(mode=0o700, parents=True)
    HISTORY.write_bytes(SENTINEL)
    apps = HISTORY.parent / 'applications'
    apps.mkdir(mode=0o700)
    for name in ('org.gnome.Nautilus.desktop', 'folio.desktop'):
        (apps / name).write_text('[Desktop Entry]\nType=Application\nName=Fixture\n'
                                 'Exec=/usr/bin/false\nMimeType=inode/directory;\n', encoding='utf-8')
    FIXTURE['handler']('org.gnome.Nautilus.desktop')
    assert cmd(env, '/usr/bin/xdg-mime', 'query', 'default', 'inode/directory') == b'org.gnome.Nautilus.desktop\n'


def stop(env):
    FIXTURE['handler']('org.gnome.Nautilus.desktop')
    assert b'Stopped' in cmd(env, '/usr/bin/python', '-B', '/work/extras/privacy/control.py',
                             'recent', 'stop', '--confirm', 'CHANGE')
    assert state(env) == (b'false\n', b'false\n') and WRITES.read_bytes() == b'set\n'
    assert LOCK.is_file() and JOURNAL.is_file()
    WRITES.unlink()
    FIXTURE['handler']('folio.desktop')
    assert cmd(env, '/usr/bin/xdg-mime', 'query', 'default', 'inode/directory') == b'folio.desktop\n'


def rust_stop(env):
    run = FIXTURE['installed']
    args = ('recents', 'stop')
    tty = {'args': args, 'preview': b'GNOME:',
           'prompt_text': b'Type STOP to continue, or Enter to cancel: '}
    FIXTURE['handler']('folio.desktop')
    gtk3, history, mime = (stamp(p) for p in (GTK3, HISTORY, MIME))
    cmd(env, BIN, *args, status=1)
    cmd(env, BIN, *args, '--yes', status=2)
    preview = cmd(env, BIN, 'recents', 'plan', 'stop')
    assert b'GNOME' in preview and b'GTK 3' in preview and b'GTK 4' in preview
    assert b'not change Folio' in preview and SENTINEL not in preview
    assert b'Cancelled' in run(env, **tty, reply=b'\n', expected=3)
    assert stamp(GTK3) == gtk3 and not any(p.exists() for p in (GTK4, LOCK, JOURNAL, WRITES))
    assert state(env) == (b'', b'true\n')

    newer = ORIGINAL + b'\n# newer GTK setting\n'
    run(env, **tty, reply=b'STOP\n', expected=1, action=lambda: GTK3.write_bytes(newer))
    assert GTK3.read_bytes() == newer and not JOURNAL.exists() and not GTK4.exists()
    assert not WRITES.exists() and state(env) == (b'', b'true\n')
    GTK3.write_bytes(ORIGINAL)
    gtk3 = stamp(GTK3)

    NOOP.touch(exist_ok=False)
    try:
        run(env, **tty, reply=b'STOP\n', expected=1)
    finally:
        NOOP.unlink()
    assert WRITES.read_bytes() == b'set\n' and state(env) == (b'', b'true\n')
    assert json.loads(JOURNAL.read_bytes())['phase'] == 'changing'
    assert stamp(GTK3) == gtk3 and not GTK4.exists()
    WRITES.unlink()
    restore(env)
    assert not JOURNAL.exists() and not WRITES.exists()

    result = run(env, **tty, reply=b'STOP\n')
    assert b'verified' in result and SENTINEL not in result
    assert WRITES.read_bytes() == b'set\n' and state(env) == (b'false\n', b'false\n')
    assert json.loads(JOURNAL.read_bytes())['phase'] == 'applied'
    assert (JOURNAL.stat().st_mode & 0o777) == 0o600
    assert (GTK3.stat().st_mode & 0o777) == 0o640 and (GTK4.stat().st_mode & 0o777) == 0o600
    assert b'gtk-recent-files-enabled=false\n' in GTK3.read_bytes()
    assert b'gtk-recent-files-enabled=false\n' in GTK4.read_bytes()
    WRITES.unlink()
    cmd(env, '/usr/bin/python', '-B', '/work/extras/privacy/control.py',
        'recent', 'restore', '--confirm', 'CHANGE')
    assert state(env) == (b'', b'true\n') and WRITES.read_bytes() == b'reset\n'
    assert not JOURNAL.exists() and not GTK4.exists() and GTK3.read_bytes() == ORIGINAL
    assert stamp(HISTORY) == history and stamp(MIME) == mime
    WRITES.unlink()
    print('fixture: installed Rust GNOME/GTK Stop preserved history and handler, refused drift, and both Restore owners accepted its journal')


def check(env):
    setup(env)
    history = stamp(HISTORY)
    assert state(env) == (b'', b'true\n')
    rust_stop(env)
    stop(env)
    owned = stamp(JOURNAL)
    old3, old4 = stamp(GTK3), stamp(GTK4)
    mime = stamp(MIME)

    out = restore(env, columns=120)
    assert b'Restored and verified' in out and b'no user override' in out
    assert WRITES.read_bytes() == b'reset\n'
    WRITES.unlink()
    assert state(env) == (b'', b'true\n') and not JOURNAL.exists() and not GTK4.exists()
    assert GTK3.read_bytes() == ORIGINAL and GTK3.stat().st_mode == old3[1]
    assert stamp(HISTORY) == history and stamp(MIME) == mime

    set_true(env)
    stop(env)
    owned = stamp(JOURNAL)
    old3, old4 = stamp(GTK3), stamp(GTK4)
    mime = stamp(MIME)
    assert b'Cancelled' in restore(env, reply=b'\n', expected=3)
    assert stamp(JOURNAL) == owned and stamp(GTK3) == old3 and stamp(GTK4) == old4
    assert state(env) == (b'false\n', b'false\n') and not WRITES.exists()

    def drift():
        GTK4.write_bytes(old4[-1] + MANUAL)

    out = restore(env, expected=1, action=drift)
    assert b'changed' in out.lower() or b'conflict' in out.lower()
    assert GTK4.read_bytes() == old4[-1] + MANUAL and stamp(GTK3) == old3 and stamp(JOURNAL) == owned
    assert state(env) == (b'false\n', b'false\n') and not WRITES.exists()
    GTK4.write_bytes(old4[-1])
    old4 = stamp(GTK4)
    with LOCK.open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert b'lock' in restore(env, expected=1).lower()
    assert stamp(JOURNAL) == owned and stamp(GTK3) == old3 and stamp(GTK4) == old4
    assert not WRITES.exists()

    try:
        NOOP.touch(exist_ok=False)
        out = restore(env, expected=1)
        assert b'readback' in out.lower() and b'Restored and verified' not in out
        assert stamp(JOURNAL) == owned and stamp(GTK3) == old3 and stamp(GTK4) == old4
        assert state(env) == (b'false\n', b'false\n') and WRITES.read_bytes() == b'set\n'
    finally:
        NOOP.unlink()
    WRITES.unlink()

    # Recover when a previous attempt already restored GNOME. Do not rewrite it.
    set_true(env)
    out = restore(env)
    assert b'already at its saved original' in out and b'Restored and verified' in out
    assert state(env) == (b'true\n', b'true\n') and not WRITES.exists()
    assert not JOURNAL.exists() and not GTK4.exists()
    assert GTK3.read_bytes() == ORIGINAL and GTK3.stat().st_mode == old3[1]
    assert stamp(HISTORY) == history and stamp(MIME) == mime
    print('fixture: real legacy recents Restore recovered unset or already-original GNOME and exact GTK bytes; history and handler unchanged')
    print('fixture: cancellation, GTK drift, busy lock and false-success GSettings write retained the journal without touching other targets')
    runpy.run_path('/work/tests/purge-native.py')['check'](env)


if __name__ == '__main__':
    FIXTURE['main'](check)
