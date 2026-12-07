"""Exercise legacy journal compatibility with real GSettings/dconf in a private bus.

Run only inside the offline verification capsule with /work and /usr read-only,
no host HOME or D-Bus, and writable /scratch. PREVIEW is the read-only gate;
LEGACY exercises the same journal's recoverability with the unchanged producer.
"""
import json
import os
from pathlib import Path
import select
import subprocess as sp
import sys
import tempfile
from typing import Any

SCHEMA = 'org.gnome.desktop.privacy'
KEY = 'remember-recent-files'
DCONF = f'/org/gnome/desktop/privacy/{KEY}'
TOKEN = 'fixture-history-never-read-by-rust'
POLICY = Path('/scratch/recents-policy')


def cmd(env, *argv, exit=0):
    p = sp.run(argv, env=env, cwd=env['HOME'], text=True, capture_output=True,
               stdin=sp.DEVNULL, timeout=20)
    assert p.returncode == exit, (argv, p.returncode, p.stdout, p.stderr)
    if exit == 0:
        assert not p.stderr, (argv, p.stderr)
    assert TOKEN not in p.stdout + p.stderr
    return p.stdout if exit == 0 else p.stderr


def fixture_paths(home):
    config = home / '.config'
    state = home / '.local/state'
    return (state / 'a-la-carchy/privacy/recent.json',
            config / 'gtk-3.0/settings.ini', config / 'gtk-4.0/settings.ini',
            home / '.local/share/recently-used.xbel')


def refuses_system_dconf_default(env, preview, schema, key, dconf_path, value):
    # Exercise the actual native dconf profile loader, not a mock of its CLI.
    assert Path('/etc/dconf/profile').readlink() == POLICY / 'profile'
    assert Path('/etc/dconf/db').readlink() == POLICY / 'db'
    source = POLICY / 'source'
    profile = POLICY / 'profile/user'
    database = POLICY / 'db/alc-test'
    for path in (source, profile.parent, database.parent):
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    section = dconf_path.removeprefix('/').rsplit('/', 1)[0]
    (source / 'settings').write_text(f'[{section}]\n{key}={value}\n', encoding='utf-8')
    cmd(env, '/usr/bin/dconf', 'compile', str(database), str(source))
    profile.write_text('user-db:user\nsystem-db:alc-test\n', encoding='utf-8')
    try:
        assert cmd(env, '/usr/bin/dconf', 'read', '-d', dconf_path) == value + '\n'
        assert cmd(env, '/usr/bin/gsettings', 'writable', schema, key) == 'true\n'
        assert 'system dconf default' in cmd(env, *preview, exit=1)
    finally:
        profile.unlink()
    assert cmd(env, '/usr/bin/dconf', 'read', '-d', dconf_path) == ''


def positional_record(saved, path, keys):
    wrapper = {'journal': json.loads(saved)}
    parent: Any = wrapper
    field: str | int = 'journal'
    for key in path:
        parent, field = parent[field], key
    parent[field] = [parent[field][key] for key in keys]
    return json.dumps(wrapper['journal']).encode()


def refuses_nonliteral_journal_fields(env, preview, journal, saved, *, recents=False):
    edits = [{'phase': {'applied': None}}, {'resume': None}, {'resume': {}}]
    for edit in edits:
        invalid = json.dumps({**json.loads(saved), **edit}).encode()
        journal.write_bytes(invalid)
        assert 'journal' in cmd(env, *preview, exit=1).lower(), edit
        assert journal.read_bytes() == invalid
    if recents:
        for key, value in (('raw', ''), ('effective', 'true')):
            bad = json.loads(saved)
            bad['items'][0]['original'][key] = {value: None}
            invalid = json.dumps(bad).encode()
            journal.write_bytes(invalid)
            assert 'journal' in cmd(env, *preview, exit=1).lower(), key
            assert journal.read_bytes() == invalid
    journal.write_bytes(saved)


def run(mode, cli, home, env):
    journal, gtk3, gtk4, history = fixture_paths(home)
    history.parent.mkdir(parents=True)
    history.write_text(TOKEN, encoding='utf-8')
    gtk3.parent.mkdir(parents=True)
    original = b'# personal\n[Settings]\ngtk-decoration-layout=close:\ngtk-recent-files-enabled=true\n[Other]\nsetting=example\n'
    gtk3.write_bytes(original)
    legacy = ('/usr/bin/python', '-B', '/work/extras/privacy/control.py', 'recent')
    assert cmd(env, '/usr/bin/gsettings', 'get', SCHEMA, KEY) == 'true\n'
    assert not cmd(env, '/usr/bin/dconf', 'read', DCONF)
    assert 'Stopped' in cmd(env, *legacy, 'stop', '--confirm', 'CHANGE')
    assert cmd(env, '/usr/bin/gsettings', 'get', SCHEMA, KEY) == 'false\n'
    assert cmd(env, '/usr/bin/dconf', 'read', DCONF) == 'false\n'
    saved, managed3, managed4 = [p.read_bytes() for p in (journal, gtk3, gtk4)]
    assert b'gtk-recent-files-enabled=false' in managed3 and b'gtk-recent-files-enabled=false' in managed4
    # Restore does not depend on the file manager still being Nautilus.
    (Path(env['PATH'].split(':', 1)[0]) / 'xdg-mime').write_text(
        '#!/usr/bin/sh\nprintf "folio.desktop\\n"\n', encoding='utf-8')
    if mode == 'preview':
        out = cmd(env, cli, 'recents', 'plan', 'restore')
        for phrase in ('GNOME', 'schema default', 'GTK 3', 'GTK 4', 'Nothing changed'):
            assert phrase in out, out
        if any(value in out for value in (str(home), 'gtk-decoration-layout', TOKEN)):
            raise AssertionError('preview disclosed fixture-specific settings')
        assert [p.read_bytes() for p in (journal, gtk3, gtk4)] == [saved, managed3, managed4]
        assert cmd(env, '/usr/bin/dconf', 'read', DCONF) == 'false\n'
        gtk4.write_bytes(managed4 + b'# manual edit\n')
        assert 'conflict' in cmd(env, cli, 'recents', 'plan', 'restore', exit=1).lower()
        assert gtk4.read_bytes() == managed4 + b'# manual edit\n'
        gtk4.write_bytes(managed4)
        record = json.loads(saved)
        record['items'][0]['original'] = {'raw': 'true', 'effective': 'false'}
        journal.write_text(json.dumps(record), encoding='utf-8')
        assert 'journal' in cmd(env, cli, 'recents', 'plan', 'restore', exit=1).lower()
        assert json.loads(journal.read_bytes()) == record
        assert cmd(env, '/usr/bin/dconf', 'read', DCONF) == 'false\n'
        # A serde struct accepts positional arrays by default. The legacy writer
        # emits named fields; only the three-item list itself is positional.
        for path, keys in (
            ((), ('context', 'version', 'phase', 'items')),
            (('context',), ('home', 'roots')),
            (('context', 'roots'), ('cache', 'config', 'data', 'state')),
            (('items', 0), ('id', 'original', 'target')),
            (('items', 0, 'original'), ('raw', 'effective')),
            (('items', 0, 'target'), ('raw', 'effective')),
            (('items', 1), ('id', 'original', 'target')),
            (('items', 2), ('id', 'original', 'target')),
        ):
            malformed = positional_record(saved, path, keys)
            journal.write_bytes(malformed)
            assert 'journal' in cmd(env, cli, 'recents', 'plan', 'restore', exit=1).lower()
            assert journal.read_bytes() == malformed, path
        assert cmd(env, '/usr/bin/dconf', 'read', DCONF) == 'false\n'
        journal.write_bytes(saved)
        refuses_nonliteral_journal_fields(env, (cli, 'recents', 'plan', 'restore'), journal, saved, recents=True)
        refuses_system_dconf_default(env, (cli, 'recents', 'plan', 'restore'), SCHEMA, KEY, DCONF, 'false')
        assert [p.read_bytes() for p in (journal, gtk3, gtk4)] == [saved, managed3, managed4]
        assert cmd(env, '/usr/bin/dconf', 'read', DCONF) == 'false\n'
        alternate = {**env, 'GSETTINGS_BACKEND': 'memory'}
        assert 'backend' in cmd(alternate, cli, 'recents', 'plan', 'restore', exit=1)
        alternate = {**env, 'XDG_DATA_DIRS': str(home / 'other-schemas')}
        assert 'backend' in cmd(alternate, cli, 'recents', 'plan', 'restore', exit=1)
        # Partial restores can leave a formerly absent file already removed.
        gtk4.unlink()
        out = cmd(env, cli, 'recents', 'plan', 'restore')
        assert 'GTK 4: already at its saved original' in out
        assert journal.read_bytes() == saved and not gtk4.exists()
        print('Native recents preview accepted the legacy journal and refused GTK drift, '
              'contradictory originals, eight non-object record shapes and a system dconf default.')
    elif mode != 'legacy':
        raise AssertionError('unrecognized fixture phase')
    assert 'restored' in cmd(env, *legacy, 'restore', '--confirm', 'CHANGE')
    assert cmd(env, '/usr/bin/gsettings', 'get', SCHEMA, KEY) == 'true\n'
    assert not cmd(env, '/usr/bin/dconf', 'read', DCONF)
    assert not journal.exists() and gtk3.read_bytes() == original and not gtk4.exists()
    assert history.read_text(encoding='utf-8') == TOKEN
    print('Legacy recovery in the same private bus restored the unset key and exact GTK 3 bytes; history stayed.')


def run_thumbnails(cli, home, env):
    """Real GSettings/dconf with only the fixed Nautilus key in a fixture schema."""
    schema = 'org.gnome.nautilus.preferences'
    key = 'show-image-thumbnails'
    dconf_path = '/org/gnome/nautilus/preferences/show-image-thumbnails'
    get = ('/usr/bin/gsettings', 'get', schema, key)
    read = ('/usr/bin/dconf', 'read', dconf_path)
    set_value = ('/usr/bin/gsettings', 'set', schema, key)
    legacy = ('/usr/bin/python', '-B', '/work/extras/privacy/control.py', 'thumbnails')
    preview = (cli, 'thumbnails', 'plan', 'restore')
    journal = home / '.local/state/a-la-carchy/privacy/thumbnails.json'
    cache = home / '.cache/thumbnails/normal/fixture'
    assert 'No legacy thumbnails journal' in cmd(env, *preview)
    assert not journal.exists()

    schemas = Path('/scratch/thumbnail-schemas')
    assert Path('/usr/share/glib-2.0/schemas').readlink() == schemas
    schemas.mkdir(mode=0o700)
    (schemas / f'{schema}.gschema.xml').write_text(f'''<schemalist>
  <schema id="{schema}" path="/org/gnome/nautilus/preferences/">
    <key name="{key}" type="s">
      <choices><choice value="always"/><choice value="local-only"/><choice value="never"/></choices>
      <default>'local-only'</default>
    </key>
  </schema>
</schemalist>''', encoding='utf-8')
    cmd(env, '/usr/bin/glib-compile-schemas', '--strict', str(schemas))
    cache.parent.mkdir(parents=True)
    cache.write_text(TOKEN, encoding='utf-8')
    assert cmd(env, *get) == "'local-only'\n" and not cmd(env, *read)
    for explicit, phrase in ((None, 'no user override'), ("'always'", 'always')):
        if explicit is not None:
            cmd(env, *set_value, explicit)
        assert 'Stopped' in cmd(env, *legacy, 'stop', '--confirm', 'CHANGE')
        saved = journal.read_bytes()
        assert cmd(env, *get) == cmd(env, *read) == "'never'\n"
        out = cmd(env, *preview)
        assert all(text in out for text in ('Nautilus', phrase, 'Nothing changed')), out
        assert str(home) not in out and journal.read_bytes() == saved
        assert cmd(env, *read) == "'never'\n"
        assert cache.read_text(encoding='utf-8') == TOKEN

        malformed = json.loads(saved)
        malformed['items'][0]['original'] = {'raw': "'local-only'", 'effective': "'always'"}
        journal.write_text(json.dumps(malformed), encoding='utf-8')
        assert 'journal' in cmd(env, *preview, exit=1).lower()
        assert json.loads(journal.read_bytes()) == malformed
        journal.write_bytes(saved)

        if explicit is None:
            refuses_nonliteral_journal_fields(env, preview, journal, saved)
            for path, keys in (
                (('items', 0), ('id', 'original', 'target')),
                (('items', 0, 'original'), ('raw', 'effective')),
                (('items', 0, 'target'), ('raw', 'effective')),
            ):
                invalid = positional_record(saved, path, keys)
                journal.write_bytes(invalid)
                assert 'journal' in cmd(env, *preview, exit=1).lower()
                assert journal.read_bytes() == invalid
            invalid_target = json.loads(saved)
            invalid_target['items'][0]['target'] = {'raw': "'always'", 'effective': "'always'"}
            forged = json.dumps(invalid_target).encode()
            journal.write_bytes(forged)
            assert 'journal' in cmd(env, *preview, exit=1).lower()
            assert journal.read_bytes() == forged
            journal.write_bytes(saved)
            alternate = {**env, 'GSETTINGS_BACKEND': 'memory'}
            assert 'backend' in cmd(alternate, *preview, exit=1)
            refuses_system_dconf_default(env, preview, schema, key, dconf_path, "'always'")
            assert cmd(env, *read) == "'never'\n" and journal.read_bytes() == saved
            cmd(env, '/usr/bin/gsettings', 'reset', schema, key)
            assert 'already at its saved original' in cmd(env, *preview)
            assert not cmd(env, *read) and journal.read_bytes() == saved
        else:
            cmd(env, *set_value, explicit)
            assert 'already at its saved original' in cmd(env, *preview)
            assert cmd(env, *read) == explicit + '\n' and journal.read_bytes() == saved

        cmd(env, *set_value, "'local-only'")
        assert 'conflict' in cmd(env, *preview, exit=1).lower()
        assert cmd(env, *read) == "'local-only'\n" and journal.read_bytes() == saved
        cmd(env, *set_value, "'never'")
        assert 'restored' in cmd(env, *legacy, 'restore', '--confirm', 'CHANGE')
        assert not journal.exists()
        assert cmd(env, *read) == (explicit + '\n' if explicit is not None else '')
        assert cache.read_text(encoding='utf-8') == TOKEN
    print('Thumbnail preview distinguished unset and explicit originals, refused drift and malformed ownership, and left the cache intact; legacy Restore did the writes.')
    print('Native thumbnail guards refused positional records, a wrong managed target, an alternate backend and a system default; already-original settings were preserved.')


def main(mode, executable):
    assert os.getuid() != 0 and Path(os.environ['TMPDIR']) == Path('/scratch')
    assert not os.environ.get('DBUS_SESSION_BUS_ADDRESS')
    with tempfile.TemporaryDirectory(prefix='alc-r-', dir='/scratch') as temp:
        base = Path(temp)
        home = base / 'home'
        home.mkdir(mode=0o700)
        runtime = base / 'runtime'
        runtime.mkdir(mode=0o700)
        sock = runtime / 'bus'
        tools = base / 'tools'
        tools.mkdir(mode=0o700)
        mime = tools / 'xdg-mime'
        mime.write_text('#!/usr/bin/sh\nprintf "org.gnome.Nautilus.desktop\\n"\n', encoding='utf-8')
        mime.chmod(0o700)
        env = {'HOME': str(home), 'PATH': f'{tools}:/usr/bin', 'LANG': 'C.UTF-8',
               'XDG_RUNTIME_DIR': str(runtime), 'DBUS_SESSION_BUS_ADDRESS': f'unix:path={sock}',
               'TMPDIR': str(base)}
        bus = base / 'dbus.conf'
        bus.write_text(f'''<busconfig>
 <type>session</type><auth>EXTERNAL</auth><listen>unix:path={sock}</listen>
 <servicedir>/usr/share/dbus-1/services</servicedir>
 <policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy>
</busconfig>''', encoding='utf-8')
        p = sp.Popen(['/usr/bin/dbus-daemon', f'--config-file={bus}', '--nofork', '--print-address=1'],
                     env=env, stdout=sp.PIPE, text=True)
        try:
            assert p.stdout is not None
            assert select.select([p.stdout], [], [], 5)[0], 'private bus did not start'
            assert p.stdout.readline().startswith(f'unix:path={sock},guid=') and sock.is_socket()
            if mode == 'thumbnails':
                run_thumbnails(executable, home, env)
            else:
                run(mode, executable, home, env)
        finally:
            p.terminate()
            try:
                p.wait(timeout=5)
            except sp.TimeoutExpired:
                p.kill()
                p.wait(timeout=5)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], str(Path(sys.argv[2]).absolute()))
