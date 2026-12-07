"""Installed Restore against real private GSettings/dconf and a legacy journal.

Run only in the offline capsule with its synthetic HOME, /etc and user bus.
The GSettings boundary forwards to the native binary and records writes; one
explicit test lets the wrapper report success without writing the setting.
"""
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shutil
import struct
import subprocess as sp
import sys
import termios
import time

HOME = Path('/scratch/home')
RUNTIME = Path('/run/user/1000')
SOCKET = RUNTIME / 'bus'
ADDRESS = f'unix:path={SOCKET}'
BIN = '/scratch/install/bin/a-la-carchy'
SCHEMA = 'org.gnome.nautilus.preferences'
KEY = 'show-image-thumbnails'
DCONF = '/org/gnome/nautilus/preferences/show-image-thumbnails'
MIME = HOME / '.config/hyprland-mimeapps.list'
CACHE = HOME / '.cache/thumbnails/normal/fixture'
JOURNAL = HOME / '.local/state/a-la-carchy/privacy/thumbnails.json'
LOCK = JOURNAL.with_name('operation.lock')
WRITES = Path('/scratch/gsettings-write-calls')
NOOP = Path('/scratch/no-op-settings-write')
TOKEN = b'synthetic-thumbnail-not-for-print'
PROMPT = b'Type RESTORE to continue, or Enter to cancel: '


def command(env, *argv, status=0):
    p = sp.run(argv, env=env, cwd=HOME, stdin=sp.DEVNULL, capture_output=True, timeout=18)
    assert p.returncode == status, (argv, p.returncode, p.stdout, p.stderr)
    assert not p.stderr or status != 0, (argv, p.stderr)
    return p


def handler(name):
    MIME.write_text(f'[Default Applications]\ninode/directory={name};\n', encoding='utf-8')


def stamp(path):
    st = path.stat()
    return st.st_ino, st.st_mode, st.st_mtime_ns, st.st_ctime_ns, path.read_bytes()


def raw(env):
    return command(env, '/usr/bin/dconf', 'read', DCONF).stdout


def set_value(env, value):
    command(env, '/fixture/gsettings-real', 'set', SCHEMA, KEY, value)


def installed(env, *, reply=b'RESTORE\n', expected=0, action=None, columns=80, prompt=True,
              args=('thumbnails', 'restore'), preview=b'Nautilus thumbnail setting:', prompt_text=PROMPT):
    master, slave = pty.openpty()
    attr = termios.tcgetattr(slave)
    attr[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attr)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24 if columns == 80 else 40, columns, 0, 0))
    try:
        with sp.Popen([BIN, *args], env=env, cwd=HOME,
                      stdin=slave, stdout=slave, stderr=slave) as child:
            os.close(slave)
            slave = None
            output = bytearray()
            until = time.monotonic() + 22
            prompted = False
            try:
                while time.monotonic() < until:
                    if not select.select([master], [], [], max(0, until - time.monotonic()))[0]:
                        break
                    try:
                        block = os.read(master, 4096)
                    except OSError as e:
                        if e.errno != errno.EIO:
                            raise
                        break
                    if not block:
                        break
                    output.extend(block)
                    assert len(output) < 16_384
                    if not prompted and prompt_text in output:
                        assert preview in output
                        prompted = True
                        if action is not None:
                            action()
                        os.write(master, reply)
                code = child.wait(timeout=3)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
            assert code == expected, ('installed-restore', args, code, bytes(output))
            assert prompted == prompt, bytes(output)
            assert os.fsencode(HOME) not in output and TOKEN not in output
            return bytes(output).replace(b'\r\n', b'\n')
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)


def setup(env):
    schemas = Path('/scratch/thumbnail-schemas')
    assert Path('/usr/share/glib-2.0/schemas').readlink() == schemas
    schemas.mkdir(mode=0o700)
    (schemas / f'{SCHEMA}.gschema.xml').write_text(f'''<schemalist>
  <schema id="{SCHEMA}" path="/org/gnome/nautilus/preferences/">
    <key name="{KEY}" type="s">
      <choices><choice value="always"/><choice value="local-only"/><choice value="never"/></choices>
      <default>'local-only'</default>
    </key>
  </schema>
</schemalist>''', encoding='utf-8')
    command(env, '/usr/bin/glib-compile-schemas', '--strict', str(schemas))
    MIME.parent.mkdir(mode=0o700)
    apps = HOME / '.local/share/applications'
    apps.mkdir(parents=True, mode=0o700)
    for app in ('org.gnome.Nautilus.desktop', 'folio.desktop'):
        (apps / app).write_text('[Desktop Entry]\nType=Application\nName=Fixture\n'
                                'Exec=/usr/bin/false\nMimeType=inode/directory;\n', encoding='utf-8')
    handler('org.gnome.Nautilus.desktop')
    assert command(env, '/usr/bin/xdg-mime', 'query', 'default', 'inode/directory').stdout == b'org.gnome.Nautilus.desktop\n'
    CACHE.parent.mkdir(parents=True)
    CACHE.write_bytes(TOKEN)


def stop(env):
    assert 'Stopped' in command(env, '/usr/bin/python', '-B', '/work/extras/privacy/control.py',
                                'thumbnails', 'stop', '--confirm', 'CHANGE').stdout.decode()
    assert raw(env) == b"'never'\n" and JOURNAL.is_file() and LOCK.is_file()
    assert WRITES.read_bytes() == b'set\n'
    WRITES.unlink()


def rust_stop(env, cached):
    args = ('thumbnails', 'stop')
    preview = ('thumbnails', 'plan', 'stop')
    consent = {'args': args, 'prompt_text': b'Type STOP to continue, or Enter to cancel: '}
    assert not LOCK.exists() and not JOURNAL.exists() and not raw(env)
    command(env, BIN, *args, status=1)
    command(env, BIN, *args, '--yes', status=2)
    assert b'never' in command(env, BIN, *preview).stdout
    handler('folio.desktop')
    installed(env, args=args, expected=1, prompt=False)
    handler('org.gnome.Nautilus.desktop')
    installed(env, **consent, reply=b'\n', expected=3)
    assert not LOCK.exists() and not JOURNAL.exists() and not WRITES.exists() and not raw(env)

    installed(env, **consent, reply=b'STOP\n', expected=1, action=lambda: set_value(env, "'always'"))
    # The fixture edit goes through gsettings-real, not the wrapper that
    # records attempted writes by the controller.
    assert not WRITES.exists() and raw(env) == b"'always'\n" and not JOURNAL.exists()
    changed = installed(env, **consent, reply=b'STOP\n')
    assert b'verified' in changed and raw(env) == b"'never'\n" and stamp(CACHE) == cached
    record = json.loads(JOURNAL.read_bytes())
    assert record['phase'] == 'applied' and record['items'][0]['original'] == {
        'raw': "'always'", 'effective': "'always'",
    }
    assert stat_mode(JOURNAL) == 0o600 and stat_mode(LOCK) == 0o600
    assert WRITES.read_bytes() == b'set\n'
    WRITES.unlink()
    owned = stamp(JOURNAL)
    installed(env, args=args, expected=1, prompt=False)
    assert stamp(JOURNAL) == owned and not WRITES.exists()
    command(env, '/usr/bin/python', '-B', '/work/extras/privacy/control.py',
            'thumbnails', 'restore', '--confirm', 'CHANGE')
    assert not JOURNAL.exists() and raw(env) == b"'always'\n"
    assert WRITES.read_bytes() == b'set\n'
    command(env, '/fixture/gsettings-real', 'reset', SCHEMA, KEY)
    WRITES.unlink()
    # A setting already disabled by the user is not taken into ownership.
    command(env, '/fixture/gsettings-real', 'set', SCHEMA, KEY, "'never'")
    installed(env, args=args, prompt=False)
    assert not JOURNAL.exists() and raw(env) == b"'never'\n" and not WRITES.exists()
    command(env, '/fixture/gsettings-real', 'reset', SCHEMA, KEY)

    NOOP.touch()
    try:
        installed(env, **consent, reply=b'STOP\n', expected=1)
    finally:
        NOOP.unlink()
    assert not raw(env) and stamp(CACHE) == cached
    assert json.loads(JOURNAL.read_bytes())['phase'] == 'changing'
    assert WRITES.read_bytes() == b'set\n'
    WRITES.unlink()
    installed(env)
    assert not JOURNAL.exists() and not raw(env) and not WRITES.exists()
    print('fixture: installed Rust thumbnail Stop verifies consent, exact ownership, legacy and Rust recovery, and cache preservation')


def stat_mode(path):
    return path.stat().st_mode & 0o777


def tests(env):
    assert not raw(env)
    setup(env)
    cached = stamp(CACHE)
    rust_stop(env, cached)
    stop(env)
    out = installed(env)
    assert b'Restored and verified' in out
    assert not JOURNAL.exists() and not raw(env) and stamp(CACHE) == cached
    assert WRITES.read_bytes() == b'reset\n'
    WRITES.unlink()

    set_value(env, "'always'")
    stop(env)
    owned = stamp(JOURNAL)
    piped = command(env, BIN, 'thumbnails', 'restore', status=1)
    assert b'interactive terminal' in piped.stderr and not piped.stdout
    generic = MIME.with_name('mimeapps.list')
    generic.write_bytes(MIME.read_bytes())
    without_desktop = {k: v for k, v in env.items() if k != 'XDG_CURRENT_DESKTOP'}
    assert command(without_desktop, '/usr/bin/xdg-mime', 'query', 'default', 'inode/directory').stdout == b'org.gnome.Nautilus.desktop\n'
    assert b'standard Omarchy desktop' in installed(without_desktop, expected=1, prompt=False)
    assert stamp(JOURNAL) == owned and raw(env) == b"'never'\n" and not WRITES.exists()
    generic.unlink()
    handler('folio.desktop')
    assert b'Nautilus as the default folder handler' in installed(env, expected=1, prompt=False)
    assert stamp(JOURNAL) == owned and raw(env) == b"'never'\n" and not WRITES.exists()
    handler('org.gnome.Nautilus.desktop')
    for reply in (b'\n', b'\x04'):
        assert b'Cancelled' in installed(env, reply=reply, expected=3)
        assert stamp(JOURNAL) == owned and raw(env) == b"'never'\n" and not WRITES.exists()
    assert b'changed' in installed(env, expected=1, action=lambda: set_value(env, "'local-only'")).lower()
    assert stamp(JOURNAL) == owned and raw(env) == b"'local-only'\n" and not WRITES.exists()
    set_value(env, "'never'")
    replacement = JOURNAL.with_name('replacement.json')
    def replace_journal():
        replacement.write_bytes(owned[-1])
        replacement.replace(JOURNAL)
    assert b'journal' in installed(env, expected=1, action=replace_journal).lower()
    newer = stamp(JOURNAL)
    assert newer[0] != owned[0] and newer[-1] == owned[-1] and not WRITES.exists()
    assert b'Nautilus as the default folder handler' in installed(env, expected=1, action=lambda: handler('folio.desktop'))
    assert stamp(JOURNAL) == newer and raw(env) == b"'never'\n" and not WRITES.exists()
    handler('org.gnome.Nautilus.desktop')
    config = MIME.parent
    moved = HOME / '.config-before-confirm'
    def replace_config():
        config.rename(moved)
        shutil.copytree(moved, config)
    try:
        assert b'standard Omarchy desktop' in installed(env, expected=1, action=replace_config)
        assert stamp(JOURNAL) == newer and raw(env) == b"'never'\n" and not WRITES.exists()
    finally:
        if moved.exists():
            shutil.rmtree(config)
            moved.rename(config)
    with LOCK.open('rb') as hold:
        fcntl.flock(hold, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert b'lock' in installed(env, expected=1).lower()
    assert stamp(JOURNAL) == newer and raw(env) == b"'never'\n" and not WRITES.exists()
    other_bus = dict(env, DBUS_SESSION_BUS_ADDRESS='unix:path=/scratch/foreign-bus')
    assert b'session bus' in installed(other_bus, expected=1, prompt=False).lower()
    assert stamp(JOURNAL) == newer and raw(env) == b"'never'\n" and not WRITES.exists()

    try:
        NOOP.touch(exist_ok=False)
        out = installed(env, expected=1)
        assert b'readback' in out.lower() and b'Restored and verified' not in out
        assert raw(env) == b"'never'\n" and stamp(JOURNAL) == newer
        assert WRITES.read_bytes() == b'set\n'
    finally:
        NOOP.unlink()
    WRITES.unlink()
    out = installed(env, columns=120)
    assert b'Restored and verified' in out and raw(env) == b"'always'\n"
    assert not JOURNAL.exists() and WRITES.read_bytes() == b'set\n' and stamp(CACHE) == cached
    WRITES.unlink()
    stop(env)
    set_value(env, "'always'")
    out = installed(env)
    assert b'already at its saved original' in out and b'Restored and verified' in out
    assert not JOURNAL.exists() and not WRITES.exists() and stamp(CACHE) == cached
    print('fixture: installed Rust Restore recovered unset and explicit legacy originals and cleared the journal only after readback')
    print('fixture: cancellation, drift, journal/config replacement, busy lock, non-Nautilus handler, non-Omarchy session, foreign bus and a no-op write preserved recovery')


def main(check=tests):
    assert os.getuid() == os.geteuid() == 1000 and os.environ['TMPDIR'] == '/scratch'
    assert Path('/scratch').is_mount() and RUNTIME.is_mount() and RUNTIME.stat().st_mode & 0o077 == 0
    assert all(Path(p).is_mount() and os.statvfs(p).f_flag & os.ST_RDONLY
               for p in ('/work', '/usr/bin', '/usr/bin/gsettings', '/fixture/gsettings-real', '/etc/passwd'))
    assert not Path('/run/dbus/system_bus_socket').exists() and 'DBUS_SESSION_BUS_ADDRESS' not in os.environ
    assert not SOCKET.exists()
    env = {'HOME': str(HOME), 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
           'XDG_CURRENT_DESKTOP': 'Hyprland', 'XDG_RUNTIME_DIR': str(RUNTIME),
           'DBUS_SESSION_BUS_ADDRESS': ADDRESS, 'TMPDIR': '/scratch'}
    pw = command(env, '/usr/bin/getent', '-s', 'files', 'passwd', '1000').stdout
    assert pw.split(b':')[5] == os.fsencode(HOME)
    cfg = Path('/scratch/session.conf')
    cfg.write_text(f'''<busconfig>
 <type>session</type><auth>EXTERNAL</auth><listen>{ADDRESS}</listen>
 <servicedir>/usr/share/dbus-1/services</servicedir>
 <policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy>
</busconfig>''', encoding='utf-8')
    bus = sp.Popen(['/usr/bin/dbus-daemon', f'--config-file={cfg}', '--nofork', '--print-address=1'],
                   env=env, stdout=sp.PIPE)
    try:
        assert bus.stdout is not None and select.select([bus.stdout], [], [], 5)[0]
        assert bus.stdout.readline().startswith(os.fsencode(ADDRESS + ',guid=')) and SOCKET.is_socket()
        check(env)
    finally:
        bus.terminate()
        try:
            bus.wait(timeout=5)
        except sp.TimeoutExpired:
            bus.kill()
            bus.wait(timeout=5)


if __name__ == '__main__':
    main()
