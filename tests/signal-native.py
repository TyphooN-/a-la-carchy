"""Prove Signal rule ownership, review and restore with a disposable HOME."""
import json
import os
from pathlib import Path
import runpy
import subprocess as sp
import sys
import tempfile


BATCH = runpy.run_path(str(Path(__file__).with_name('batch-native.py')))
Session = BATCH['Session']
FRAME = BATCH['FRAME']
identity = BATCH['PTY']['identity']
ENABLE = b'Prevent Signal startup pointer snap'
RESTORE = b"Remove A La Carchy's Signal rule"
ENABLE_ID = 'prevent-signal-pointer-snap'
RESTORE_ID = 'restore-signal-pointer-snap'
PROMPT = b'Type APPLY to apply'
MANAGED = b'''
-- A La Carchy: Signal startup pointer
o.window("(?i)^signal(-desktop)?$", {
  name = "a-la-carchy-signal-no-activation-focus",
  focus_on_activate = false,
})
'''
PERSONAL = b'''
-- Don't move the pointer when Signal requests focus on startup.
o.window("(?i)^signal(-desktop)?$", {
  name = "local-signal-no-activation-focus",
  focus_on_activate = false,
})
'''
SHORTCUT = b'''
-- A La Carchy: Passwords shortcut
local alc_keyboard = require("default.hypr.keyboard")
o.rebind("SUPER + SHIFT + " .. alc_keyboard.key("SLASH"), "Passwords", { launch = "/usr/bin/keepassxc" })
'''
OLD_IDS = (
    'install-keepassxc', 'remove-onepassword', 'remove-libreoffice', 'remove-localsend',
    'remove-obsidian', 'remove-pinta', 'use-keepass-shortcut', 'restore-password-shortcut',
    'stop-recents', 'restore-recents', 'stop-thumbnails', 'restore-thumbnails',
    'purge-recents', 'purge-thumbnails',
)


def main(exe, upstream):
    original = (upstream / 'config/hypr/hyprland.lua').read_bytes()
    original_binding = (upstream / 'config/hypr/bindings.lua').read_bytes()
    with tempfile.TemporaryDirectory(prefix='alc-signal-') as temp:
        home = Path(temp).resolve()
        config = home / '.config'
        path = config / 'hypr/hyprland.lua'
        path.parent.mkdir(parents=True)
        path.write_bytes(original)
        path.chmod(0o640)
        binding = path.with_name('bindings.lua')
        binding.write_bytes(original_binding)
        before = identity(path)
        binding_before = identity(binding)
        profile = config / 'a-la-carchy/selections.json'
        profile.parent.mkdir(mode=0o700)
        prior = {'version': 1, 'options': dict.fromkeys(OLD_IDS, False), 'webapps': {}}
        profile.write_text(json.dumps(prior), encoding='utf-8')
        profile.chmod(0o600)
        saved = identity(profile)
        env = {'HOME': str(home), 'PATH': '/usr/bin', 'LANG': 'C.UTF-8', 'TERM': 'xterm'}

        def launch(*args, env=env, input=None):
            return sp.run([exe, *args], env=env, input=input, capture_output=True, timeout=5)

        def view(verb, *args, **kwargs):
            return launch('signal', 'plan', verb, *args, **kwargs)

        def one_change(verb, message):
            with Session([exe, 'signal', verb], env, 80, 24) as p:
                p.expect(PROMPT)
                p.send(b'APPLY\n'); p.expect(message); p.done()

        old_preview = launch('profile', 'preview')
        assert old_preview.returncode == 0 and b'0 selected' in old_preview.stdout, old_preview
        assert identity(profile) == saved and identity(path) == before
        with Session([exe], env, 80, 24) as p:
            p.expect(b'0 selected'); p.expect(FRAME)
            p.send(b'\t\t\t'); p.expect(b'> [ ] ' + ENABLE); p.expect(FRAME)
            p.send(b' '); p.expect(b'> [X] ' + ENABLE); p.expect(FRAME)
            p.send(b'a'); p.expect(b'hypr/hyprland.lua'); p.expect(PROMPT)
            assert identity(path) == before and identity(profile) == saved
            p.send(b'\n'); p.expect(b'Cancelled. No batch actions ran.'); p.expect(FRAME)
            assert identity(path) == before and identity(profile) == saved
            p.send(b's'); p.expect(b'Saved selections.json'); p.send(b'q'); p.done()
        choices = json.loads(profile.read_bytes())
        assert choices == {**prior, 'options': {**prior['options'], ENABLE_ID: True, RESTORE_ID: False}}
        saved = identity(profile)
        assert identity(path) == before

        preview = launch('profile', 'preview')
        assert preview.returncode == 0 and not preview.stderr
        assert ENABLE in preview.stdout and b'Preview only.' in preview.stdout
        for args in [('profile', 'apply'), ('signal', 'enable'), ('signal', 'restore')]:
            piped = launch(*args, input=b'APPLY\n')
            assert piped.returncode == 1 and b'interactive terminal' in piped.stderr
            assert not piped.stdout
        assert identity(path) == before and identity(profile) == saved

        with Session([exe, 'profile', 'apply'], env, 80, 24) as p:
            p.expect(PROMPT)
            p.send(b'APPLY\n'); p.expect(b'Verified: ' + ENABLE); p.expect(b'Batch complete.'); p.done()
        installed = identity(path)
        assert installed[-1] == original + MANAGED and path.stat().st_mode & 0o777 == 0o640
        assert identity(binding) == binding_before
        assert set(path.parent.iterdir()) == {path, binding}
        assert b'already installed' in view('enable').stdout
        with Session([exe, 'signal', 'enable'], env, 80, 24) as p:
            p.expect(b'already installed'); p.done()
        assert identity(path) == installed

        with Session([exe, 'signal', 'restore'], env, 80, 24) as p:
            p.expect(PROMPT)
            newer = original + MANAGED + b'-- edited while reviewing\n'
            path.write_bytes(newer)
            p.send(b'APPLY\n'); p.expect(b'changed after the preview'); p.done(1)
        assert path.read_bytes() == newer
        for verb in ('enable', 'restore'):
            assert view(verb).returncode == 1, 'changed rule/loader was accepted'
        assert path.read_bytes() == newer
        path.write_bytes(original + MANAGED)

        choices['options'][RESTORE_ID] = True
        profile.write_text(json.dumps(choices), encoding='utf-8')
        saved = identity(profile)
        installed = identity(path)
        conflict = launch('profile', 'preview')
        assert conflict.returncode == 1 and b'not both' in conflict.stderr
        assert identity(path) == installed and identity(profile) == saved

        one_change('restore', b'Verified: ' + RESTORE)
        assert path.read_bytes() == original and path.stat().st_mode & 0o777 == 0o640
        assert b'No A La Carchy Signal rule to remove' in view('restore').stdout
        assert identity(binding) == binding_before and identity(profile) == saved

        # A missing legacy option is still malformed, not silently defaulted.
        incomplete = {**choices, 'options': {**choices['options']}}
        del incomplete['options']['remove-pinta']
        profile.write_text(json.dumps(incomplete), encoding='utf-8')
        invalid = identity(profile)
        result = launch('profile', 'preview')
        assert result.returncode == 1 and b'profile is invalid' in result.stderr
        assert identity(profile) == invalid and path.read_bytes() == original

        profile.write_text(json.dumps(prior), encoding='utf-8')
        with Session([exe, 'signal', 'enable'], env, 80, 24) as p:
            p.expect(PROMPT)
            p.send(b'\n'); p.expect(b'Cancelled. Nothing was written.'); p.done(3)
        assert path.read_bytes() == original
        one_change('enable', b'Verified: ' + ENABLE)
        assert path.read_bytes() == original + MANAGED

        # The existing Passwords override is still recognized without
        # consulting a package inventory, even with the managed loader.
        binding.write_bytes(original_binding + SHORTCUT)
        binding_with_shortcut = identity(binding)
        compatible = launch('shortcut', 'plan', 'use')
        assert compatible.returncode == 0 and b'already in the requested state' in compatible.stdout
        with Session([exe], env, 80, 24) as p:
            p.expect(FRAME)
            p.send(b'\t\t\t'); p.expect(b'> [ ] ' + ENABLE); p.expect(FRAME)
            p.send(b'\x1b[B'); p.expect(b'> [ ] ' + RESTORE); p.expect(FRAME)
            p.send(b' '); p.expect(b'> [X] ' + RESTORE); p.expect(FRAME)
            p.send(b'a'); p.expect(PROMPT)
            p.send(b'APPLY\n'); p.expect(b'Verified: ' + RESTORE); p.done()
        assert path.read_bytes() == original and identity(binding) == binding_with_shortcut

        path.write_bytes(original + PERSONAL)
        personal = identity(path)
        for verb in ('enable', 'restore'):
            result = view(verb)
            assert result.returncode == 0 and b'personal Signal rule' in result.stdout
            assert not result.stderr and identity(path) == personal
        for verb in ('enable', 'restore'):
            with Session([exe, 'signal', verb], env, 80, 24) as p:
                p.expect(b'personal Signal rule'); p.done()
            assert identity(path) == personal

        outside = home / 'unrelated.lua'
        path.rename(outside)
        outside.write_bytes(original)
        outsider = identity(outside)
        path.symlink_to(outside)
        assert view('enable').returncode == 1 and view('restore').returncode == 1
        assert path.is_symlink() and identity(outside) == outsider
        path.unlink()
        os.link(outside, path)
        hardlink = identity(outside)
        assert view('enable').returncode == 1 and view('restore').returncode == 1
        assert os.path.samefile(path, outside) and identity(outside) == hardlink
        path.unlink()
        os.mkfifo(path)
        assert view('enable').returncode == 1 and view('restore').returncode == 1
        assert path.is_fifo()
        path.unlink()
        assert view('enable').returncode == 1 and not path.exists()
        assert launch('signal', 'enable', '--yes').returncode == 2

        # An admitted XDG config root must target that root only.
        alternate = home / 'alternatecfg'
        other = alternate / 'hypr/hyprland.lua'
        other.parent.mkdir(parents=True)
        other.write_bytes(original)
        result = view('enable', env={**env, 'XDG_CONFIG_HOME': str(alternate)})
        assert result.returncode == 0 and ENABLE in result.stdout and other.read_bytes() == original
        assert not path.exists()
        assert view('enable', env={**env, 'XDG_CONFIG_HOME': str(home.parent)}).returncode == 1
    print('Signal PTY: opt-in, old profile, save/cancel, confirm, idempotence, drift, owned restore, and personal rule preserved.')
    print('Signal refusals: conflicting selections, piped approval, unsafe paths and ad hoc flags.')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
