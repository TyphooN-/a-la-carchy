"""Drive the installed CLI in a private, offline PTY and HOME."""
import fcntl
import json
import os
from pathlib import Path
import pty
import runpy
import struct
import subprocess as sp
import sys
import tempfile
import termios

PTY = runpy.run_path(str(Path(__file__).with_name('webapps-native.py')))
FRAME = b'Space Toggle'
RESIZE_WARNING = b'Resize terminal or Q to quit'


class Session:
    def __init__(self, argv, env, cols, rows):
        self.master, self.slave = pty.openpty()
        self.resize(cols, rows)
        self.original = termios.tcgetattr(self.slave)
        self.process = sp.Popen(argv, env=env, stdin=self.slave, stdout=self.slave, stderr=self.slave)
        self.reader = PTY['Reader'](self.master)
        self.offset = 0

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        PTY['reap'](self.process)
        os.close(self.master)
        os.close(self.slave)

    def expect(self, text):
        self.offset = self.reader.until(text, self.offset)

    def send(self, text):
        os.write(self.master, text)

    def resize(self, cols, rows):
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))

    def done(self, code=0):
        assert self.process.wait(timeout=5) == code
        assert termios.tcgetattr(self.slave) == self.original, 'terminal was not restored'


def compact_editor(exe):
    with tempfile.TemporaryDirectory(prefix='alc-small-') as temp:
        home = Path(temp).resolve()
        config = home / '.config/a-la-carchy/selections.json'
        env = {'HOME': str(home), 'PATH': '/usr/bin', 'LANG': 'C.UTF-8', 'TERM': 'xterm'}
        for cols, rows in ((80, 5), (20, 24)):
            with Session([exe], env, cols, rows) as p:
                p.expect(RESIZE_WARNING[:cols - 1])
                p.send(b' sq'); p.done()
            assert not config.parent.exists(), 'resize-only screen saved hidden choices'

        with Session([exe], env, 80, 24) as p:
            p.expect(FRAME)
            p.send(b' '); p.expect(b'> [X] Install KeePassXC'); p.expect(FRAME)
            p.resize(80, 5); p.expect(RESIZE_WARNING)
            p.resize(21, 6); p.expect(b'> [X] Install')
            p.send(b' '); p.expect(b'> [ ] Install')
            p.send(b' '); p.expect(b'> [X] Install')
            p.resize(80, 24); p.expect(FRAME)
            p.send(b's'); p.expect(b'Saved selections.json')
            assert config.exists()
            saved = PTY['identity'](config)
            assert {name for name, enabled in json.loads(saved[-1])['options'].items() if enabled} == {
                'install-keepassxc',
            }
            p.resize(80, 5); p.expect(RESIZE_WARNING)
            # Quit remains reachable; staging, saving, and leaving for details
            # or review must not respond to keys behind the resize warning.
            p.send(b'\t sdaq'); p.done()
        assert PTY['identity'](config) == saved, 'resize-only screen changed a saved profile'
    print('Compact PTY: hidden edits refused; resize recovered the selection and quit restored the terminal.')


def main(exe, upstream):
    compact_editor(exe)
    for cols, rows in ((80, 24), (120, 40)):
        with tempfile.TemporaryDirectory(prefix='alc-batch-') as temp:
            home = Path(temp).resolve()
            data = home / '.local/share'
            (data / 'applications').mkdir(parents=True)
            live = data / 'applications/ChatGPT.desktop'
            hidden = data / 'applications/Old Chat.desktop.alc-hidden'
            stock = (upstream / 'applications/ChatGPT.desktop').read_bytes()
            live.write_bytes(stock)
            hidden.write_bytes(stock)
            launchers = {path: PTY['identity'](path) for path in (live, hidden)}

            def unchanged_launchers():
                assert set(live.parent.iterdir()) == launchers.keys()
                assert {path: PTY['identity'](path) for path in launchers} == launchers

            recent = data / 'recently-used.xbel'
            history = b'fictional clipboard/history contents'
            recent.write_bytes(history)
            config = home / '.config/a-la-carchy/selections.json'
            env = {'HOME': str(home), 'PATH': '/usr/bin', 'LANG': 'C.UTF-8', 'TERM': 'xterm'}
            with Session([exe], env, cols, rows) as p:
                p.expect(b'> [ ] Install KeePassXC')
                p.expect(FRAME)
                assert not config.exists()
                p.send(b'\t'); p.expect(b'> [ ] Stop new GNOME/GTK recents'); p.expect(FRAME)
                p.send(b'\x1b[B'); p.expect(b'> [ ] Restore saved GNOME/GTK recents'); p.expect(FRAME)
                p.send(b' '); p.expect(b'> [X] Restore saved GNOME/GTK recents'); p.expect(FRAME)
                p.send(b'\t'); p.expect(b'> [ ] Purge shared GTK recents'); p.expect(FRAME)
                p.send(b' '); p.expect(b'> [X] Purge shared GTK recents'); p.expect(FRAME)
                p.send(b'\t'); p.expect(b'[Desktop]'); p.expect(FRAME)
                p.send(b'\t'); p.expect(b'> Available  ChatGPT'); p.expect(b'Set aside  Old Chat')
                p.expect(b'Read-only  S Save')
                p.send(b' '); p.expect(b'2 selected'); p.expect(PTY['READ_ONLY'])
                p.expect(b'Read-only  S Save')
                p.send(b'\x1b[B'); p.expect(b'> Set aside  Old Chat'); p.expect(b'Read-only  S Save')
                p.send(b' '); p.expect(b'2 selected'); p.expect(PTY['READ_ONLY'])
                assert recent.read_bytes() == history and not config.exists()
                unchanged_launchers()
                p.send(b's'); p.expect(b'Saved selections.json')
                saved = json.loads(config.read_bytes())
                assert saved['version'] == 1 and saved['webapps'] == {}
                expected_on = {'restore-recents', 'purge-recents'}
                assert {name for name, enabled in saved['options'].items() if enabled} == expected_on
                assert len(saved['options']) >= 12 and config.stat().st_mode & 0o077 == 0
                assert recent.read_bytes() == history
                p.send(b'a'); p.expect(b'No saved GNOME/GTK recents settings to restore.')
                p.expect(b'Apply 1 operation(s)'); p.expect(b'Type PURGE to apply')
                p.send(b'\n'); p.expect(b'Cancelled.'); p.expect(b'Read-only  S Save')
                assert recent.read_bytes() == history
                unchanged_launchers()
                p.send(b'q'); p.done()
                capture = bytes(p.reader.data)
            # Config reuse requires neither editing choices nor applying automatically.
            with Session([exe], env, cols, rows) as p:
                p.expect(b'2 selected'); p.expect(FRAME)
                assert recent.read_bytes() == history
                p.send(b'a'); p.expect(b'Apply 1 operation(s)'); p.expect(b'Type PURGE to apply')
                p.send(b'PURGE\n'); p.expect(b'Batch complete.'); p.done()
            assert not recent.exists()
            unchanged_launchers()
            assert json.loads(config.read_bytes()) == saved
            assert sp.run([exe, 'profile', 'apply'], env=env, input=b'PURGE\n', capture_output=True,
                          timeout=5).returncode == 1
            before = config.read_bytes()
            config.write_bytes(before.replace(b'"purge-recents": true',
                                             b'"purge-recents": true, "purge-recents": false'))
            invalid = sp.run([exe, 'profile', 'preview'], env=env, capture_output=True, timeout=5)
            assert invalid.returncode == 1 and b'invalid' in invalid.stderr
            recent.write_bytes(history)
            for launcher, action in (('ChatGPT', 'hide'), ('Old Chat', 'restore')):
                old = {**saved, 'webapps': {launcher: action}}
                config.write_text(json.dumps(old), encoding='utf-8')
                prior = PTY['identity'](config)
                refused = sp.run([exe, 'profile', 'preview'], env=env, capture_output=True, timeout=5)
                message = b'The profile contains deferred launcher actions. No changes made.'
                assert refused.returncode == 1 and not refused.stdout and message in refused.stderr
                for args in ([exe], [exe, 'profile', 'apply']):
                    with Session(args, env, cols, rows) as p:
                        p.expect(message); p.done(1)
                assert PTY['identity'](config) == prior and recent.read_bytes() == history
                unchanged_launchers()
            inert = {**saved, 'webapps': {'ChatGPT': None, 'Old Chat': None}}
            config.write_text(json.dumps(inert), encoding='utf-8')
            prior = PTY['identity'](config)
            preview = sp.run([exe, 'profile', 'preview'], env=env, capture_output=True, timeout=5)
            assert preview.returncode == 0 and not preview.stderr
            assert b'2 selected' in preview.stdout and b'Preview only. No batch actions ran.' in preview.stdout
            assert PTY['identity'](config) == prior and recent.read_bytes() == history
            unchanged_launchers()
            print(f'{cols}x{rows} checkbox screen:')
            print(capture.split(b'\x1b[2J\x1b[H')[-2].decode(errors='replace').replace('\r', ''))
    print('Batch PTY: multi-category Space, save/reopen, cancel, confirmed apply, pipe and duplicate-key refusals')
    print('Launcher tab stayed read-only; saved actions blocked the batch, null launcher rows remained compatible.')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
