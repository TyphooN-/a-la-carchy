#!/usr/bin/env python3
"""Omarchy subscription-line ABI, run against a captured native source tree."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ['ALACARCHY_AGENTS_SOURCE'])
SPEC = importlib.util.spec_from_file_location('line_native_stage', ROOT / 'extras/local-router-stats/stage_plugin.py')
assert SPEC is not None and SPEC.loader is not None
STAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STAGE)


def function(text, name):
    pattern = r'^  function ' + re.escape(name) + r'\([^\n]*\) \{\n.*?^  \}'
    matches = re.findall(pattern, text, re.M | re.S)
    if len(matches) != 1:
        raise AssertionError(f'expected one native function: {name}')
    return matches[0]


def binding(text, name):
    pattern = r'^  readonly property var ' + re.escape(name) + r': ([^\n]+)$'
    matches = re.findall(pattern, text, re.M)
    if len(matches) != 1:
        raise AssertionError(f'expected one native binding: {name}')
    return matches[0]


class LineNative(unittest.TestCase):
    def js(self, inputs, program, marker):
        child = subprocess.run(['node', '-e', program], input=json.dumps(inputs),
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(child.stdout.strip(), marker)

    def test_main_preserves_distinct_lines_and_counts_accounts_once(self):
        source = (SOURCE / 'Main.qml').read_text()
        main = STAGE.transform_main(source)
        native = ('accountLines', 'lineId', 'orderedProviders', 'moveProvider', 'localModelAdded')
        if '  function launchModeFor(provider) {' in source:
            for name in ('launchModeKey', 'launchModeFor', 'setLaunchMode'):
                self.assertEqual(function(main, name), function(source, name), name)
        for name in native:
            self.assertEqual(function(main, name), function(source, name), name)
        functions = '\n'.join(function(main, name) for name in (*native, 'displayProvider',
            'balanceValue', 'spendValue', 'recordedTokenCounters', 'validRecordedTokens',
            'recordedTokenWindows', 'recordedTokenLabel', 'recordedTokenProviderText',
            'recordedTokenTotalsFor'))
        self.js({'functions': functions, 'panel': binding(main, 'panelProviders'),
                 'accounting': binding(main, 'undatedTokenTotals')}, r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const seed = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const writes = [];
const ctx = vm.createContext({
  providerOrder: ['claude/second', 'local/fixture', 'claude/first@example.invalid', 'previous'],
  orderFile: {setText: text => writes.push(text)}, defaultAgent: '', addedLocalModels: [],
  hermesAccountingAgent: {record: null}, hermesId: () => false, hermesEntry: () => null,
  hermesCleanRecord: row => row, quotaCalibrationFor: () => null, syncedStatsFor: () => null,
  aggregateData: null, numberValue: value => Number(value || 0), formatTokenCount: String,
});
vm.runInContext(seed.functions, ctx, {timeout: 1000});
const first = Object.freeze({id:'first', email:'first@example.invalid',
  limits:[{label:'five-hour'}], plan:'Pro', todayTotalTokens:11});
const second = Object.freeze({id:'second', limits:[{label:'weekly'}], plan:'Max', todayTotalTokens:20});
const accounts = Object.freeze([first, second]);
const cloud = ctx.displayProvider({id:'claude', ready:true, accounts});
const observer = ctx.displayProvider({id:'fixture-observer', readOnly:true, accounts, tierLabel:'fixture'});
assert.equal(cloud.readOnly, false);
assert.equal(cloud.accounts, accounts);
assert.equal(JSON.stringify(cloud.accountSwitch), '{"threshold":95}');
assert.equal(observer.readOnly, true);
assert.equal(observer.accounts.length, 0);
assert.equal(observer.accountSwitch, null);
ctx.enabledProviders = Object.freeze([cloud, observer]);
ctx.subscribedProviders = ctx.enabledProviders;
ctx.localModelLines = [{providerId:'local', lineId:'local/fixture', localModel:{host:'',target:'fixture'}},
  {providerId:'local', lineId:'local/remote/fixture', localModel:{host:'remote',target:'remote/fixture'}}];
const original = JSON.stringify(ctx.enabledProviders);
ctx.panelProviders = vm.runInContext(seed.panel, ctx, {timeout: 1000});
const ids = ['claude/second', 'local/fixture', 'claude/first@example.invalid', 'fixture-observer'];
assert.deepEqual(Array.from(ctx.panelProviders, ctx.lineId), ids);
assert.equal(ctx.panelProviders[0].account, second);
assert.equal(ctx.panelProviders[0].limits, second.limits);
assert.equal(ctx.panelProviders[2].account, first);
assert.equal(ctx.panelProviders[2].tierLabel, 'Pro');
const summary = vm.runInContext(seed.accounting, ctx, {timeout: 1000});
assert.deepEqual(JSON.parse(JSON.stringify(summary.cloud.today)),
  {value:31, known:2, sources:3, overflow:false});
ctx.moveProvider('claude/first@example.invalid', 0);
assert.equal(writes.length, 1);
assert.deepEqual(JSON.parse(writes[0]), [ids[2], ids[0], ids[1], ids[3], 'previous']);
assert.equal(JSON.stringify(ctx.enabledProviders), original);
console.log('LINE_MAIN_OK');
''', 'LINE_MAIN_OK')

    def test_main_refuses_drift_in_subscription_line_shape(self):
        source = (SOURCE / 'Main.qml').read_text()
        anchor = 'lineId: p.providerId + "/" + (a.email || a.id),'
        self.assertEqual(source.count(anchor), 1)
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            STAGE.transform_main(source.replace(anchor, 'lineId: p.providerId,'))

    def test_matched_line_plugin_stages_exact_native_dependencies(self):
        original = (SOURCE / 'Panel.qml').read_text()
        with tempfile.TemporaryDirectory(prefix='line-stage-') as folder:
            clone = Path(folder) / 'clone'
            STAGE.stage(SOURCE, clone, 'fixture.subscription-lines')
            panel = (clone / 'Panel.qml').read_text()
            for name in ('runLine', 'makeDefault', 'signInAgain', 'localLineActions'):
                self.assertEqual(function(panel, name), function(original, name), name)
            self.assertNotIn('import "../panels/', panel)
            self.assertIn('AgentsTailscaleIcon {', panel)
            self.assertEqual((clone/'AgentsTailscaleIcon.qml').read_bytes(),
                             (SOURCE.parent/'panels/tailscale/TailscaleIcon.qml').read_bytes())
            self.assertEqual((clone/'AgentsReorder.js').read_text(), STAGE.navigation_module().REORDER_JS)
            self.assertIn('model: root.indexShown ? root.providerRowsModel : null', panel)
            self.assertIn('note: index === 0 && section.noteInRow ? section.provider : null', panel)
            self.assertIn('recordedTokenHeader.implicitHeight + Style.space(16) + column.implicitHeight', panel)

    def test_bundle_mutations_refuse_before_staging(self):
        for relative in ('agents/Main.qml', 'agents/Panel.qml', 'agents/Agent.qml',
                         'panels/elsewhen/Model.js', 'panels/tailscale/TailscaleIcon.qml'):
            with self.subTest(path=relative), tempfile.TemporaryDirectory(prefix='line-drift-') as folder:
                tree = Path(folder) / 'native'
                shutil.copytree(SOURCE.parent, tree)
                part = tree / relative
                part.chmod(0o600)
                part.write_bytes(part.read_bytes() + b'\n// unreviewed source\n')
                target = Path(folder) / 'clone'
                with self.assertRaisesRegex(ValueError, 'unsupported'):
                    STAGE.stage(tree / 'agents', target, 'fixture.subscription-lines')
                self.assertFalse(target.exists())

    def test_files_from_two_reviewed_releases_are_never_combined(self):
        navigation = STAGE.navigation_module()
        release = navigation.line_release((SOURCE / 'Panel.qml').read_text())
        self.assertIsNotNone(release)
        self.assertEqual(len({r['panel'] for r in navigation.LINE_NATIVE}), len(navigation.LINE_NATIVE))
        for member in ('main', 'agent', 'reorder', 'icon'):
            # This tree's own file, recorded only under some other reviewed release.
            navigation.LINE_NATIVE = (dict(release, **{member: '0' * 64}), dict(release, panel='1' * 64))
            with self.subTest(member=member), patch.object(STAGE, 'navigation_module', return_value=navigation):
                with self.assertRaisesRegex(ValueError, 'unsupported'):
                    STAGE.render(SOURCE, 'fixture.subscription-lines')
        navigation.LINE_NATIVE = (release,)
        with patch.object(STAGE, 'navigation_module', return_value=navigation):
            STAGE.render(SOURCE, 'fixture.subscription-lines')

    def test_more_tiles_use_the_glyph_without_requesting_missing_icons(self):
        panel = STAGE.render(SOURCE, 'fixture.subscription-lines')['Panel.qml']
        self.js({'icons': function(panel, 'iconCandidatesForProvider')}, r'''
const assert = require('node:assert/strict');
const source = JSON.parse(require('node:fs').readFileSync(0, 'utf8')).icons;
const icons = require('node:vm').runInNewContext(source + '\niconCandidatesForProvider', {
  Qt: {resolvedUrl: path => path}, Util: {luminance: value => value}
});
for (const surface of [0.1, 0.9]) {
  for (const [providerId, more] of [['more-subscriptions','moreSubscriptions'], ['more-providers','moreProviders']])
    assert.deepEqual(Array.from(icons({providerId, more}, surface)), []);
  assert.deepEqual(Array.from(icons({providerId:'opencode-go', iconId:'opencode'}, surface)),
    surface > 0.5 ? ['assets/opencode-light.svg', 'assets/opencode.svg'] : ['assets/opencode.svg']);
}
console.log('glyph fallback');
''', 'glyph fallback')

    def test_model_mix_says_it_describes_cloud_history(self):
        panel = STAGE.render(SOURCE, 'fixture.subscription-lines')['Panel.qml']
        self.assertEqual(panel.count('phrases.push("Cloud history · " + Commons.I18n.t("agents.mostlyModel").arg(topModel))'), 1)
        self.assertEqual(panel.count('agents.mostlyModel'), 1)

    def test_native_actions_target_an_account_and_ignore_read_only_rows(self):
        panel = STAGE.render(SOURCE, 'fixture.subscription-lines')['Panel.qml']
        names = ('signOutArgs', 'removable', 'confirmDelete', 'renameAccount', 'desktopFor',
                 'launchDesktop', 'runLine', 'useAccount', 'supportsSignIn', 'signInAgain',
                 'launches', 'defaultIdFor', 'makeDefault')
        modes = '  function prefersGui(provider) {' in panel
        if modes:
            names += ('prefersGui',)
        self.js({'functions': '\n'.join(function(panel, n) for n in names), 'modes': modes}, r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const seed = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const actions = [], remembered = [];
let lookups = false;
const ctx = vm.createContext({Util: {execArgv: args => actions.push(Array.from(args))},
  usage: {defaultAgent: '', launchModeFor: () => 'gui', setLaunchMode: (p, mode) => remembered.push([p.lineId, mode])},
  selectDefault: {}, close: () => {}, addStage: '', addProcess: {running:false}, isChinaRegion: false,
  signOutProviders: ['claude'], desktopApps: {claude: seed.modes ? {id:'fixture', name:'Fixture', installable:true} : 'fixture'},
  signInProviders: [{providerId:'claude'}],
  DesktopEntries: {applications: {values:[{}]}, byId: () => { if (!lookups) throw Error('unexpected desktop lookup'); return null; }},
  harnessFor: p => p ? 'claude' : '', opensInAgent: () => false,
  beginAdd: (p, privateSlot, retry, command) => actions.push(Array.from(command)),
  setProviderShown: (p, shown) => actions.push(['visibility', p, shown]),
});
ctx.root = ctx;
vm.runInContext(seed.functions, ctx, {timeout: 1000});
const account = {id:'fixture-second', active:false};
const native = {providerId:'claude', lineId:'claude/fixture-second', account};
const readonly = {...native, readOnly:true};
assert.deepEqual(Array.from(ctx.signOutArgs(readonly)), []);
assert.equal(ctx.removable(readonly), false);
ctx.deleteTarget = readonly;
ctx.confirmDelete();
assert.equal(ctx.deleteTarget, null);
ctx.renameAccount(readonly, account, 'Name');
ctx.useAccount(readonly, account);
ctx.signInAgain(readonly, account);
ctx.runLine(readonly);
ctx.launchDesktop(readonly);
ctx.makeDefault(readonly, account);
if (seed.modes) assert.equal(ctx.prefersGui(readonly), false);
assert.deepEqual(actions, []);
assert.deepEqual(remembered, []);
assert.equal(ctx.usage.defaultAgent, '');
assert.deepEqual(Array.from(ctx.signOutArgs(native)), ['claude', 'fixture-second']);
assert.equal(ctx.removable(native), true);
ctx.renameAccount(native, account, 'Name');
ctx.makeDefault(native, account);
ctx.signInAgain(native, account);
lookups = true;
ctx.runLine(native);
assert.deepEqual(actions.slice(0, 3), [
  ['omarchy-agent-account-rename','claude','fixture-second','Name'],
  ['omarchy-agent-account-use','claude','fixture-second'],
  ['omarchy-agent-account-add','--events','--reauth','fixture-second','claude']]);
if (seed.modes) {
  assert.deepEqual(actions[3], ['omarchy-agent','--agent','claude','--account','fixture-second','--cli']);
  assert.equal(ctx.prefersGui(native), true);
  ctx.launchDesktop(native);
  assert.deepEqual(actions[4], ['omarchy-agent-desktop','claude','--account','fixture-second']);
  assert.deepEqual(remembered, [['claude/fixture-second','cli'],['claude/fixture-second','gui']]);
  actions.length = 0;
  ctx.addProcess.running = true;
  ctx.signInAgain(native, account);
  assert.deepEqual(actions, []);
} else assert.deepEqual(actions[3].slice(3), ['run-line','claude','fixture-second','omarchy-agent','--agent','claude']);
assert.deepEqual(Array.from(ctx.selectDefault.command), ['omarchy-default-agent','--select','claude']);
console.log('LINE_ACTIONS_OK');
''', 'LINE_ACTIONS_OK')

    def test_navigation_and_token_text_keep_distinct_subscription_lines(self):
        rendered = STAGE.render(SOURCE, 'fixture.subscription-lines')
        panel = rendered['Panel.qml']
        names = ('syncProviderRows', 'syncPanelRows', 'dragDomainCurrent', 'beginProviderDrag',
                 'dragProviderOver', 'resetProviderDrag', 'finishProviderDrag', 'settleProviderDrag',
                 'reorderProvider', 'providerCardVisible', 'lineRecordedText')
        self.js({'functions': '\n'.join(function(panel, n) for n in names),
                 'reorder': rendered['AgentsReorder.js'],
                 'owners': STAGE.limits_component_body(panel, '  readonly property var recordedLineOwners: {')}, r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const seed = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const calls = [], rows = [];
let serial = 0;
const first = {providerId:'claude', lineId:'claude/first'};
const second = {providerId:'claude', lineId:'claude/second'};
const hidden = {providerId:'observer', readOnly:true, credentialProvider:'openai-codex'};
const local = {providerId:'local', lineId:'local/model', localModel:{target:'model'}};
const fixture = [first, hidden, second, local];
const ctx = vm.createContext({providers:fixture, providerRowsByKey:{},
  providerRowsModel:{get count(){return rows.length}, get:i=>rows[i],
    insert:(i,row)=>rows.splice(i,0,{...row,serial:++serial}), remove:i=>rows.splice(i,1),
    move:(a,b,n)=>rows.splice(b,0,...rows.splice(a,n))},
  usage:{lineId:p=>p.lineId || p.providerId, panelProviders:fixture,
    moveProvider:(id,to)=>calls.push([id,to])},
  recordedTotals:{byProvider:{claude:'31 today'}}, displayWindows:()=>[],
  dragProviders:null, dragProviderId:'', dragIndex:-1, dragTarget:-1, settling:false,
  column:{spacing:8}, providerSections:{count:fixture.length,
    itemAt:i=>({height:40, visible:ctx.providerCardVisible(ctx.providers[i])})},
  dropAnimation:{stop:()=>{}}, Style:{duration:()=>0}, Qt:{callLater:fn=>fn()},
  providerIndexOfKey:()=>0, pointAtProvider:()=>{},
});
ctx.root = ctx;
ctx.Reorder = vm.createContext({});
vm.runInContext(seed.reorder, ctx.Reorder, {timeout: 1000});
vm.runInContext(seed.functions + '\nfunction owners(){' + seed.owners + '}', ctx, {timeout: 1000});
ctx.syncProviderRows();
const initial = rows.map(r=>r.serial);
assert.deepEqual(rows.map(r=>JSON.parse(r.providerKey)[0]), ['claude/first','observer','claude/second','local/model']);
ctx.recordedLineOwners = ctx.owners();
assert.equal(ctx.lineRecordedText(first, 0), '31 today');
assert.equal(ctx.lineRecordedText(second, 2), '');
ctx.reorderProvider(1);
assert.deepEqual(calls, [['claude/first',2]]);
calls.length = 0;
ctx.beginProviderDrag(2,0);
ctx.dragProviderOver(-60);
ctx.settleProviderDrag(false);
assert.deepEqual(calls, [['claude/second',0]]);
calls.length = 0;
ctx.beginProviderDrag(2,0);
ctx.usage.panelProviders = fixture.slice();
ctx.dragProviderOver(-60);
ctx.settleProviderDrag(false);
assert.equal(ctx.dragIndex,-1);
assert.deepEqual(calls, []);
ctx.providers = [{...second}, hidden, {...first}, local];
ctx.syncProviderRows();
assert.deepEqual(rows.map(r=>r.serial), [initial[2],initial[1],initial[0],initial[3]]);
ctx.recordedLineOwners = ctx.owners();
assert.equal(ctx.lineRecordedText(second,0),'31 today');
assert.equal(ctx.lineRecordedText(first,2),'');
console.log('LINE_CONTINUITY_OK');
''', 'LINE_CONTINUITY_OK')


if __name__ == '__main__':
    unittest.main()
