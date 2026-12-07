"""Exercise the installed Passwords shortcut editor with synthetic desktop state."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess as sp
import sys


Session = runpy.run_path(str(Path(__file__).with_name('batch-native.py')))['Session']
FRAME = b'Space Toggle'
INSTALL = b'Use KeePassXC for the Passwords shortcut'
RESTORE = b'Restore the stock Passwords shortcut'

# Run actual pinned Lua helper and default bindings with a non-executing Hyprland
# facade. The command is compared as data; no app or compositor is started.
LUA = '''
local root, user, expected = ...
package.path = root .. "/?.lua;" .. package.path
local bindings = {}
hl = {
  bind = function(key, command, opts) bindings[key] = {command, opts.description} end,
  unbind = function(key) bindings[key] = nil end,
  dsp = {exec_cmd = function(command) return command end},
}
require("default.hypr.helpers")
o.launch_terminal = function() return "fixture-terminal" end
o.region = function() return "global" end
require("default.hypr.bindings.applications")
local key = "SUPER + SHIFT + " .. require("default.hypr.keyboard").key("SLASH")
assert(bindings[key][1] == "omarchy-launch-1password")
dofile(user)
assert(bindings[key][1] == expected, bindings[key][1])
assert(bindings[key][2] == "Passwords")
'''


def main(exe, upstream):
    assert os.environ['HOME'] == '/scratch/home'
    assert not Path('/home').exists() and not Path('/run/user').exists()
    assert b'DBPath = /scratch/shortcut-db\n' in Path('/etc/pacman.conf').read_bytes()
    home = Path('/scratch/shortcut-home')
    hypr = home / '.config/hypr'
    hypr.mkdir(parents=True, mode=0o700)
    shutil.copyfile(upstream / 'config/hypr/hyprland.lua', hypr / 'hyprland.lua')
    path = hypr / 'bindings.lua'
    original = (upstream / 'config/hypr/bindings.lua').read_bytes()
    path.write_bytes(original)
    path.chmod(0o640)
    env = {'HOME': str(home), 'PATH': '/usr/bin', 'LANG': 'C.UTF-8', 'TERM': 'xterm',
           'OMARCHY_PATH': str(upstream)}

    def launch(*args):
        return sp.run([exe, *args], env=env, capture_output=True, timeout=10)

    def stage(session, label, down):
        session.expect(FRAME)
        session.send(b'\x1b[B' * down)
        session.expect(b'> [ ] ' + label)
        session.expect(FRAME)
        session.send(b' ')
        session.expect(b'> [X] ' + label)
        session.expect(FRAME)
        session.send(b'a')

    with Session([exe], env, 80, 24) as session:
        stage(session, INSTALL, 6)
        session.expect(b'Install KeePassXC before changing the Passwords shortcut.')
        session.expect(b'Press Enter to return')
        session.send(b'\n'); session.expect(FRAME)
        session.send(b'q'); session.done()
    assert path.read_bytes() == original and not (home / '.config/a-la-carchy').exists()

    db = Path('/scratch/shortcut-db/local')
    (db / 'keepassxc-1.0-1').mkdir(parents=True)
    (db / 'ALPM_DB_VERSION').write_text('9\n')
    (db / 'keepassxc-1.0-1/desc').write_bytes(
        b'%NAME%\nkeepassxc\n\n%VERSION%\n1.0-1\n\n%ARCH%\nany\n\n%REASON%\n0\n\n%SIZE%\n100\n\n')
    assert sp.check_output(['/usr/bin/pacman', '-Q'], env=env, timeout=7) == b'keepassxc 1.0-1\n'

    with Session([exe], env, 80, 24) as session:
        stage(session, INSTALL, 6)
        session.expect(b'Type APPLY to apply')
        assert path.read_bytes() == original
        session.send(b'\n'); session.expect(b'Cancelled.'); session.expect(FRAME)
        session.send(b'a'); session.expect(b'Type APPLY to apply')
        session.send(b'APPLY\n'); session.expect(b'Batch complete.'); session.done()
    managed = path.read_bytes()
    assert managed.startswith(original) and managed.count(b'/usr/bin/keepassxc') == 1
    assert path.stat().st_mode & 0o777 == 0o640
    lua = home / 'fixture.lua'
    lua.write_text(LUA)
    sp.run(['/usr/bin/lua', lua, upstream, path, 'uwsm-app -- /usr/bin/keepassxc'],
           env=env, check=True, timeout=8)

    with Session([exe, 'shortcut', 'restore'], env, 120, 40) as session:
        session.expect(b'Type APPLY to apply')
        newer = managed + b'-- edited during review\n'
        path.write_bytes(newer)
        session.send(b'APPLY\n'); session.expect(b'changed after the preview'); session.done(1)
    assert path.read_bytes() == newer
    assert launch('shortcut', 'plan', 'restore').returncode == 1
    path.write_bytes(managed)
    with Session([exe, 'shortcut', 'restore'], env, 120, 40) as session:
        session.expect(b'Type APPLY to apply')
        session.send(b'APPLY\n'); session.expect(b'Verified the shortcut change.'); session.done()
    assert path.read_bytes() == original and path.stat().st_mode & 0o777 == 0o640
    sp.run(['/usr/bin/lua', lua, upstream, path, 'omarchy-launch-1password'],
           env=env, check=True, timeout=8)
    path.unlink()
    outside = home / 'unrelated.lua'
    outside.write_bytes(original)
    path.symlink_to(outside)
    assert launch('shortcut', 'plan', 'use').returncode == 1
    assert path.is_symlink() and outside.read_bytes() == original
    assert launch('shortcut', 'use').returncode == 1
    print('Shortcut PTY: installed package gate, staging, cancel, stock Lua rebind, drift refusal, byte-for-byte restore, link/pipe refusals')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
