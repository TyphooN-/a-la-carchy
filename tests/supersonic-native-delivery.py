#!/usr/bin/env python3
"""Exercise canonical Supersonic packaging in a private fixture only.

ALACARCHY_CANONICAL_SUPERSONIC_SOURCE names the reviewed canonical source.
The source is never modified; mutated controls use private copies.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ['ALACARCHY_CANONICAL_SUPERSONIC_SOURCE'])
spec = importlib.util.spec_from_file_location('supersonic_delivery', ROOT/'extras/supersonic/stage_plugin.py')
DELIVERY = importlib.util.module_from_spec(spec)
spec.loader.exec_module(DELIVERY)
FILES = ('BarWidget.qml', 'Service.qml', 'IPCRequest.qml', 'ipc.py')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree(path):
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob('*') if p.is_file()}


class CanonicalDelivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='s-delivery-')
        self.root = Path(self.temp.name)
        self.source = self.root/'canonical'
        shutil.copytree(SOURCE, self.source)
        self.target = self.root/'plugins/alacarchy.supersonic'

    def tearDown(self):
        self.temp.cleanup()

    def stage(self):
        error = None
        try:
            DELIVERY.stage(self.source, self.target)
        except ValueError as exc:
            error = type(exc).__name__
        self.assertTrue(self.target.is_dir(), 'canonical native delivery was refused: ' + str(error))

    def test_canonical_delivery_retains_native_manifest_and_component_bytes(self):
        before = tree(self.source)
        self.stage()
        manifest = json.loads((self.target/'manifest.json').read_text())
        original = json.loads((self.source/'manifest.json').read_text())
        self.assertEqual(manifest['id'], 'alacarchy.supersonic')
        self.assertEqual(manifest['omarchy']['derivedFrom'], 'omarchy.supersonic')
        self.assertNotIn('clonedFrom', manifest['omarchy'])
        for field in ('schemaVersion', 'entryPoints', 'kinds', 'barWidget'):
            self.assertEqual(manifest[field], original[field], field)
        for name in ('Service.qml', 'IPCRequest.qml', 'ipc.py'):
            self.assertEqual((self.target/name).read_bytes(), (self.source/name).read_bytes(), name)
        expected = (self.source/'BarWidget.qml').read_text().replace('moduleName: "omarchy.supersonic"', 'moduleName: "alacarchy.supersonic"')
        self.assertEqual((self.target/'BarWidget.qml').read_text(), expected)
        self.assertEqual(set(tree(self.target)), set(FILES) | {'manifest.json'})
        self.assertEqual(tree(self.source), before)
        self.assertTrue(DELIVERY.managed(self.target))

    def test_real_stager_cli_accepts_canonical_source(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT/'extras/supersonic/stage_plugin.py'), '--source', str(self.source), str(self.target)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(DELIVERY.managed(self.target))

    def test_unknown_source_bytes_refuse_before_creating_target_parent(self):
        (self.source/'Service.qml').write_text((self.source/'Service.qml').read_text() + '\n// unfamiliar source\n')
        with self.assertRaises(ValueError):
            DELIVERY.stage(self.source, self.target)
        self.assertFalse(self.target.parent.exists())

    def test_unexpected_source_entry_is_not_shipped(self):
        (self.source/'foreign.qml').write_text('unregistered')
        with self.assertRaises(ValueError):
            DELIVERY.stage(self.source, self.target)
        self.assertFalse(self.target.parent.exists())

    def test_symlink_source_entry_is_refused(self):
        helper = self.source/'ipc.py'
        original = self.root/'outside.py'
        helper.rename(original)
        helper.symlink_to(original)
        with self.assertRaises((ValueError, OSError)):
            DELIVERY.stage(self.source, self.target)
        self.assertFalse(self.target.parent.exists())

    def test_fifo_source_entry_refuses_without_blocking_open(self):
        helper = self.source/'ipc.py'
        helper.unlink()
        os.mkfifo(helper)
        timed_out = False
        try:
            result = subprocess.run([sys.executable, '-B', str(ROOT/'extras/supersonic/stage_plugin.py'), '--source', str(self.source), str(self.target)], capture_output=True, text=True, timeout=2)
        except subprocess.TimeoutExpired:
            timed_out = True
        self.assertFalse(timed_out, 'nonregular input blocked before its type could be refused')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.parent.exists())

    def test_hardlinked_source_entry_is_refused(self):
        os.link(self.source/'ipc.py', self.root/'helper-link')
        with self.assertRaises(ValueError):
            DELIVERY.stage(self.source, self.target)
        self.assertFalse(self.target.parent.exists())

    def test_linked_source_parent_is_refused(self):
        alias = self.root/'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            DELIVERY.stage(alias/'canonical', self.target)
        self.assertFalse(self.target.parent.exists())

    def test_existing_target_is_preserved(self):
        self.target.mkdir(parents=True)
        (self.target/'custom').write_text('newer user data')
        before = tree(self.target)
        with self.assertRaises(ValueError):
            DELIVERY.stage(self.source, self.target)
        self.assertEqual(tree(self.target), before)

    def test_target_symlink_parent_is_refused(self):
        outside = self.root/'outside'
        outside.mkdir()
        self.target.parent.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            DELIVERY.stage(self.source, self.target)
        self.assertEqual(tree(outside), {})

    def test_manifest_cannot_authorize_modified_helper(self):
        self.stage()
        helper = self.target/'ipc.py'
        helper.write_text(helper.read_text() + '\n# foreign edit\n')
        path = self.target/'manifest.json'
        manifest = json.loads(path.read_text())
        manifest['omarchy']['managedFiles']['ipc.py'] = digest(helper)
        path.write_text(json.dumps(manifest))
        self.assertFalse(DELIVERY.managed(self.target))

    def test_unknown_target_extra_is_not_owned(self):
        self.stage()
        (self.target/'extra').write_text('unregistered')
        self.assertFalse(DELIVERY.managed(self.target))

    def test_native_enable_repeat_disable_preserves_other_widgets(self):
        path = self.root/'shell.json'
        config = {'bar': {'layout': {'left': [{'id':'alacarchy.agents', 'settings':{'retained':True}}], 'center':[{'id':'omarchy.media','maxLabelWidth':900}], 'right':[{'id':'omarchy.clock'}]}}}
        path.write_text(json.dumps(config))
        self.assertTrue(DELIVERY.configure(self.source, self.target, path, 'enable'))
        first = path.read_bytes()
        self.assertTrue(DELIVERY.configure(self.source, self.target, path, 'enable'))
        self.assertEqual(path.read_bytes(), first)
        self.assertTrue(DELIVERY.configure(self.source, self.target, path, 'check-enabled'))
        self.assertTrue(DELIVERY.configure(self.source, self.target, path, 'disable'))
        self.assertEqual(json.loads(path.read_text()), config)

    def test_known_native_enabled_state_does_not_require_source_to_be_present(self):
        self.stage()
        path = self.root/'shell.json'
        path.write_text(json.dumps({'bar':{'layout':{'center':[{'id':'alacarchy.supersonic', '_alaCarchySupersonicOriginal':None}]}}}))
        before = path.read_bytes(), tree(self.target)
        missing = self.root/'missing-canonical-source'
        self.assertTrue(DELIVERY.configure(missing, self.target, path, 'check-enabled'))
        self.assertTrue(DELIVERY.configure(missing, self.target, path, 'enable'))
        self.assertEqual((path.read_bytes(), tree(self.target)), before)

    def test_cli_enables_and_disables_with_explicit_source(self):
        path = self.root/'shell.json'
        original = {'bar': {'layout': {'center': [{'id': 'omarchy.media'}]}}}
        path.write_text(json.dumps(original))
        argv = [sys.executable, '-I', '-B', str(ROOT/'extras/supersonic/stage_plugin.py'),
                '--source', str(self.source), '--shell', str(path)]

        def invoke(mode):
            return subprocess.run([*argv, mode, str(self.target)], capture_output=True, text=True, timeout=10)

        before = path.read_bytes()
        self.assertEqual(invoke('--check-enabled').returncode, 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.target.exists())
        enabled = invoke('--enable')
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertTrue(DELIVERY.managed(self.target))
        self.assertEqual(json.loads(path.read_text())['bar']['layout']['center'][0]['id'], 'alacarchy.supersonic')
        self.assertEqual(invoke('--check-enabled').returncode, 0)
        staged = tree(self.target)
        disabled = invoke('--disable')
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        self.assertEqual(json.loads(path.read_text()), original)
        self.assertEqual(tree(self.target), staged)
        self.assertEqual(invoke('--check-disabled').returncode, 0)

    def test_legacy_plugin_is_not_silently_reused_for_native_request(self):
        legacy = self.root/'media'
        legacy.mkdir()
        (legacy/'manifest.json').write_text(json.dumps({'id':'omarchy.media','entryPoints':{'barWidget':'BarWidget.qml'}}))
        (legacy/'BarWidget.qml').write_text('import qs.Ui\nBarWidget { PopupCard { }\n// Qt.MiddleButton wheel.angleDelta.y\n}')
        DELIVERY.stage(legacy, self.target)
        path = self.root/'shell.json'
        path.write_text(json.dumps({'bar':{'layout':{'center':[{'id':'omarchy.media'}]}}}))
        DELIVERY.configure(legacy, self.target, path, 'enable')
        before = tree(self.target), path.read_bytes()
        self.assertFalse(DELIVERY.configure(self.source, self.target, path, 'check-enabled'), 'legacy UI must not satisfy the canonical enabled check')
        with self.assertRaises(ValueError):
            DELIVERY.configure(self.source, self.target, path, 'enable')
        self.assertEqual((tree(self.target), path.read_bytes()), before)


if __name__ == '__main__':
    unittest.main()
