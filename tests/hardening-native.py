"""Installed scan against synthetic proc values and legacy drop-ins; offline capsule only."""
import os
from pathlib import Path
import runpy
import stat
import subprocess as sp

PROC = Path('/proc/sys')
CONFIG = Path('/etc/sysctl.d')
HOME = Path('/scratch/home')
BIN = '/scratch/install/bin/a-la-carchy'
SECRET = b'fixture-only drop-in contents'
KEYS = ('kernel.kptr_restrict', 'kernel.dmesg_restrict',
        'kernel.yama.ptrace_scope', 'kernel.unprivileged_bpf_disabled')


def set_fixture(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)


def snapshot(root):
    entries = {}
    for p in sorted(root.rglob('*')):
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode):
            body = os.readlink(p)
        elif stat.S_ISREG(st.st_mode):
            body = p.read_bytes()
        else:
            body = None
        entries[p.relative_to(root)] = (st.st_mode, st.st_ino, st.st_nlink, st.st_mtime_ns, body)
    return entries


def scan(*args):
    p = sp.run([BIN, 'scan', *args], cwd=HOME, stdin=sp.DEVNULL,
               capture_output=True, timeout=15)
    assert p.returncode == 0 and not p.stderr, (p.returncode, p.stderr[:300])
    assert SECRET not in p.stdout
    return p.stdout.decode()


def row(text, key, decision):
    lines = text.splitlines()
    matches = [i for i, line in enumerate(lines)
               if line.rstrip().split(' ')[-1].split('=')[0] == key]
    assert len(matches) == 1, (key, matches)
    result = lines[matches[0] + 1].strip()
    assert result == f'Legacy drop-in: {decision}', (key, result, decision)


def main():
    assert os.getuid() == os.geteuid() == 0 and os.environ.get('HOME') == str(HOME)
    assert os.environ.get('TMPDIR') == '/scratch'
    assert not any(os.environ.get(name) for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'))
    assert Path('/etc/pacman.conf').is_file() and not Path('/var/lib/pacman/local').exists()
    # Before the first write: require the two synthetic mounts, not a host procfs
    # or a host sysctl directory, and a read-only projected source tree.
    mounts = {}
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        left, right = line.split(' - ', 1)
        fields = left.split()
        mounts[fields[4]] = (right.split()[0], fields[5].split(','))
    for root in (PROC, CONFIG):
        fs, options = mounts[str(root)]
        assert fs == 'tmpfs' and 'rw' in options and not any(root.iterdir())
        assert root.stat().st_uid == 0 and root.stat().st_mode & 0o022 == 0
    assert 'ro' in mounts['/work'][1] and 'ro' in mounts['/usr/bin'][1]

    # Same synthetic ALPM DB format as the package preview fixture.
    for name in ('/scratch/db/sync', '/scratch/packages', '/scratch/empty-keyring'):
        Path(name).mkdir(parents=True, mode=0o700)
    db = Path('/scratch/db/local')
    set_fixture(db / 'ALPM_DB_VERSION', b'9\n')
    set_fixture(db / 'keepassxc-1.0-1/desc',
                b'%NAME%\nkeepassxc\n\n%VERSION%\n1.0-1\n\n%ARCH%\nany\n\n%REASON%\n0\n\n%SIZE%\n100\n\n')
    inventory = sp.run(['/usr/bin/pacman', '-Q'], capture_output=True, timeout=10)
    assert inventory.returncode == 0 and inventory.stdout == b'keepassxc 1.0-1\n', (
        inventory.returncode, inventory.stdout[:300], inventory.stderr[:300])
    legacy = runpy.run_path('/work/extras/hardening/control.py', run_name='legacy_renderer_only')
    path_for = legacy['config_path']
    render = lambda name: legacy['render'](name).encode()
    for key, value in zip(KEYS, (b'2\n', b'0\n', b'3\n', b'1\n'), strict=True):
        set_fixture(PROC.joinpath(*key.split('.')), value)
    set_fixture(path_for('kptr'), render('kptr'))
    set_fixture(path_for('dmesg'), render('dmesg'))
    # A symlink to another safe file is still not a managed drop-in.
    other = CONFIG / 'not-an-owned-drop-in.conf'
    set_fixture(other, render('bpf') + SECRET)
    path_for('bpf').symlink_to(other.name)
    before = (snapshot(PROC), snapshot(CONFIG))
    assert 'Legacy drop-in:' not in scan()
    out = scan('--details')
    row(out, KEYS[0], 'template matches; runtime matches')
    row(out, KEYS[1], 'template matches; runtime differs')
    row(out, KEYS[2], 'not found')
    row(out, KEYS[3], 'could not check safely')
    assert 'Boot precedence not checked.' in out
    assert (snapshot(PROC), snapshot(CONFIG)) == before
    print('fixture: detailed scan distinguished match, runtime drift, absence and unsafe link; no changes')

    set_fixture(path_for('ptrace'), render('ptrace') + SECRET)
    path_for('bpf').unlink()
    set_fixture(path_for('bpf'), render('bpf'))
    (PROC / 'kernel/unprivileged_bpf_disabled').unlink()
    path_for('dmesg').chmod(0o622)
    before = (snapshot(PROC), snapshot(CONFIG))
    out = scan('--details')
    row(out, KEYS[1], 'could not check safely')
    row(out, KEYS[2], 'different contents; not evaluated')
    row(out, KEYS[3], 'template matches; runtime unknown')
    assert (snapshot(PROC), snapshot(CONFIG)) == before
    print('fixture: writable/custom files and unreadable runtime remained distinct and private')


if __name__ == '__main__':
    main()
