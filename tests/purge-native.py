"""Installed explicit purge: synthetic local files only, with real filesystem checks."""
import fcntl
import os
from pathlib import Path
import runpy

FIXTURE = runpy.run_path('/work/tests/thumbnail-restore-native.py')
HOME = FIXTURE['HOME']
HISTORY = HOME / '.local/share/recently-used.xbel'
LOCK = HOME / '.local/state/a-la-carchy/privacy/operation.lock'
SECRET = b'synthetic-history-token-not-for-output'
PROMPT = b'Type PURGE to permanently remove these files, or Enter to cancel: '


def check(env):
    command, bin_path, installed, stamp = (FIXTURE[k] for k in ('command', 'BIN', 'installed', 'stamp'))

    def invoke(*args, status=0, context=env):
        proc = command(context, bin_path, *args, status=status)
        assert SECRET not in proc.stdout + proc.stderr
        assert os.fsencode(HOME) not in proc.stdout + proc.stderr
        return proc.stdout

    def tty(kind, **kwargs):
        return installed(env, args=(kind, 'purge'), preview=b'not change recording',
                         prompt_text=PROMPT, **kwargs)

    old = stamp(HISTORY)
    assert b'1 local history file' in invoke('recents', 'plan', 'purge')
    assert stamp(HISTORY) == old
    invoke('recents', 'purge', status=1)
    invoke('recents', 'purge', '--yes', status=2)
    assert b'Cancelled' in tty('recents', reply=b'\n', expected=3)
    assert stamp(HISTORY) == old
    with LOCK.open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert b'lock' in tty('recents', reply=b'PURGE\n', expected=1).lower()
    assert stamp(HISTORY) == old
    assert b'changed' in tty('recents', reply=b'PURGE\n', expected=1,
                             action=lambda: HISTORY.write_bytes(SECRET)).lower()
    assert HISTORY.read_bytes() == SECRET
    peer = HISTORY.with_name('unrelated.xbel')
    peer.write_bytes(b'preserve adjacent file')
    HISTORY.unlink()
    HISTORY.symlink_to(peer)
    invoke('recents', 'plan', 'purge', status=1)
    assert HISTORY.is_symlink() and peer.read_bytes() == b'preserve adjacent file'
    HISTORY.unlink()
    HISTORY.hardlink_to(peer)
    invoke('recents', 'plan', 'purge', status=1)
    assert HISTORY.stat().st_nlink == 2
    HISTORY.unlink()
    HISTORY.write_bytes(SECRET)
    invoke('recents', 'plan', 'purge', status=1, context={**env, 'XDG_DATA_HOME': str(HOME / 'custom')})
    assert b'Verified removal' in tty('recents', reply=b'PURGE\n', columns=120)
    assert not HISTORY.exists() and peer.read_bytes() == b'preserve adjacent file'
    assert b'Nothing to purge' in invoke('recents', 'plan', 'purge')
    assert b'Nothing to purge' in tty('recents', prompt=False)

    normal = HOME / '.cache/thumbnails/normal'
    large = normal.parent / 'large'
    normal.mkdir(parents=True)
    large.mkdir()
    first, second = normal / ('ab' * 16 + '.png'), large / ('cd' * 16 + '.png')
    keep = normal / 'not-a-thumbnail.png'
    for path in (first, second, keep):
        path.write_bytes(SECRET)
    assert b'2 local thumbnail files' in invoke('thumbnails', 'plan', 'purge')
    assert first.is_file() and second.is_file()
    assert b'Cancelled' in tty('thumbnails', reply=b'\n', expected=3)
    bad = normal / ('ef' * 16 + '.png')
    bad.symlink_to(peer)
    invoke('thumbnails', 'plan', 'purge', status=1)
    assert bad.is_symlink() and first.is_file() and second.is_file()
    bad.unlink()
    assert b'changed' in tty('thumbnails', reply=b'PURGE\n', expected=1,
                             action=lambda: bad.write_bytes(SECRET)).lower()
    assert all(path.is_file() for path in (first, second, bad, keep))
    assert b'Verified removal' in tty('thumbnails', reply=b'PURGE\n')
    assert not any(path.exists() for path in (first, second, bad))
    assert keep.read_bytes() == SECRET and normal.is_dir() and large.is_dir()
    assert b'Nothing to purge' in invoke('thumbnails', 'plan', 'purge')
    assert not FIXTURE['WRITES'].exists()
    print('fixture: installed purge preserved adjacent data and settings, refused links and drift, and verified exact removal after terminal consent')
