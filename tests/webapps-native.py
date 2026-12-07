"""Exercise the installed read-only launcher CLI in an offline sandbox.

Usage: python -I -B tests/webapps-native.py INSTALLED_BIN PINNED_APPLICATIONS
Fixture launchers are never executed.
"""
import errno
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time

READ_ONLY = b'Launcher listing is read-only in this release.'


class Reader:
    def __init__(self, fd):
        self.fd = fd
        self.data = bytearray()

    def until(self, marker, start=0):
        deadline = time.monotonic() + 7
        while marker not in self.data[start:]:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.fd], [], [], remaining)[0]:
                raise AssertionError(f'timed out waiting for {marker!r}: {bytes(self.data)!r}')
            try:
                chunk = os.read(self.fd, 4096)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                chunk = b''
            if not chunk or len(self.data) + len(chunk) > 32768:
                raise AssertionError(f'output ended or exceeded bound: {bytes(self.data)!r}')
            self.data.extend(chunk)
        return self.data.index(marker, start) + len(marker)


def reap(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


def refuse(argv, env):
    master, slave = pty.openpty()
    try:
        original = termios.tcgetattr(slave)
        process = subprocess.Popen(argv, env=env, stdin=slave, stdout=slave, stderr=slave)
        try:
            reader = Reader(master)
            reader.until(READ_ONLY)
            assert process.wait(timeout=5) == 2, bytes(reader.data)
            assert termios.tcgetattr(slave) == original
        finally:
            reap(process)
    finally:
        os.close(master)
        os.close(slave)


def identity(path):
    st = path.stat()
    return (st.st_ino, st.st_mode, st.st_mtime_ns, st.st_ctime_ns, path.read_bytes())


def main(executable, pinned):
    with tempfile.TemporaryDirectory(prefix='alc-app-') as temp:
        home = Path(temp).resolve()
        local = home / '.local/share'
        apps = local / 'applications'
        apps.mkdir(parents=True)
        env = {
            'HOME': str(home), 'PATH': '/usr/bin', 'LANG': 'C.UTF-8', 'TERM': 'xterm',
            'XDG_DATA_HOME': str(local),
        }
        app = apps / 'ChatGPT.desktop'
        hidden = apps / 'Previously Set Aside.desktop.alc-hidden'
        original = (pinned / app.name).read_bytes()
        for path in (app, hidden):
            path.write_bytes(original)
            path.chmod(0o640)
        icon = local / 'icons' / 'chatgpt.png'
        icon.parent.mkdir()
        icon.write_bytes(b'fixture icon, not launched')

        orig = {path: identity(path) for path in (app, hidden, icon)}
        cases = (('hide', 'ChatGPT'), ('restore', 'Previously Set Aside'))
        for prefix in ((), ('plan',)):
            for verb, name in cases:
                refuse([executable, 'webapps', *prefix, verb, name], env)
                assert set(apps.iterdir()) == {app, hidden}
                assert {path: identity(path) for path in orig} == orig
        print('Installed PTY refused direct and preview forms of both launcher moves.')

        # Compare the complete pinned catalog separately from the PTY fixture.
        # A new or reclassified stock entry calls for an explicit audit.
        supported = {
            'Amap', 'Basecamp', 'Bilibili', 'ChatGPT', 'DeepSeek', 'Discord',
            'Google Contacts', 'Google Maps', 'Google Messages', 'Google Photos',
            'HEY', 'Netflix', 'Qwen', 'Spotify', 'Weibo', 'WhatsApp', 'X', 'YouTube', 'Zoom',
        }
        other = {
            'Activity Monitor', 'Game Vibes', 'Herdr', 'foot', 'omarchy-agent',
            'omarchy-browser', 'omarchy-launch-editor', 'omarchy-terminal',
        }
        # Older intentional pins have a different catalog; exercise the common
        # positive and negative controls there without claiming full coverage.
        full_catalog = os.environ.get('ALC_EXPECT_QUATTRO_CATALOG') == '1'
        if not full_catalog:
            supported = {'ChatGPT', 'HEY', 'Zoom', 'Google Maps'}
            other = {'omarchy-agent'}
        else:
            assert {p.stem for p in pinned.glob('*.desktop')} == supported | other
        for name in sorted((supported | other) - {app.stem}):
            shutil.copyfile(pinned / f'{name}.desktop', apps / f'{name}.desktop')
        before = {path: identity(path) for path in apps.iterdir()}
        listing = subprocess.run([executable, 'webapps'], env=env, text=True,
                                 capture_output=True, check=True, timeout=5)
        rows = listing.stdout.splitlines()
        assert rows[:2] == ['', 'Omarchy web app launchers (read-only)'], rows[:2]
        states = dict.fromkeys(supported, 'Available')
        states['Previously Set Aside'] = 'Set aside'
        assert rows[2:] == [f'  {state}  {name}' for name, state in sorted(states.items())], rows[2:]
        assert 'https://' not in listing.stdout and 'http://' not in listing.stdout and not listing.stderr
        assert {path: identity(path) for path in apps.iterdir()} == before
        assert identity(icon) == orig[icon]
        print(f'Installed CLI accepted {len(supported)} pinned web launchers and excluded {len(other)} other entries.')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(str(Path(sys.argv[1]).resolve(strict=True)), Path(sys.argv[2]).resolve(strict=True))
