#!/usr/bin/env python3
"""Exercise the native card projection, with no provider access or account files."""
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'extras/agents-clone/native'))
import accounts


# Optional argument: exercise the functions from a generated plugin, not the Python templates.
def functions():
    if len(sys.argv) > 1:
        plugin = Path(sys.argv[1])
        panel = plugin / json.loads((plugin / 'manifest.json').read_bytes())['entryPoints']['barWidget']
        main = panel.with_name('Main.qml').read_text()
        assert 'accountLines(subscriptionCards(subscribedProviders))' in main
        view = panel.read_text()
    else:
        main = accounts.inventory() + accounts.CARDS
        view = accounts.CODEX_TOTAL
    for source, name in ((main, 'hermesQuotaFresh'), (main, 'mirrorsQuota'),
                         (main, 'subscriptionCards'), (view, 'codexSummaryOwner'),
                         (view, 'codexProviderTotal')):
        marker = '  function ' + name + '('
        start = source.index(marker)
        yield source[start:source.index('\n  }', start) + 4]


TEST = r'''
const assert = require('node:assert/strict')
const {test} = require('node:test')
const quotaNowMs = Date.UTC(2026, 0, 2, 12)
const setting = (key, fallback) => fallback
const at = seconds => quotaNowMs + seconds * 1000
const limit = (label, percent, seconds) => ({label, percent, resetsAt:new Date(at(seconds)).toISOString()})
const week = limit('7-day window', .65, 523800)
const first = {providerId:'codex-hermes-'+'a'.repeat(64), credentialProvider:'openai-codex',
  readOnly:true, tierLabel:'Business Standard', limitsStale:false, limitsFetchedAt:at(-300),
  limits:[limit('5-hour window', 0, 17700), week]}
const second = {...first, providerId:'codex-hermes-'+'b'.repeat(64), tierLabel:'Business Premium',
  limits:[limit('7-day window', 1, 523815)]}
const native = {providerId:'codex', accounts:[], limitsStale:false, limitsFetchedAt:at(-55),
  tierLabel:'Business', limits:[limit('Weekly (7-day)', .66, 523800),limit('5h window', .08, 17940)],
  todayTotalTokens:701, totalSessions:9}
const ids = list => subscriptionCards(list).map(p => p.providerId)
const separate = (cli, slot) => {
  const list = [second,cli,slot]
  assert.deepEqual(ids(list), list.map(p => p.providerId))
}
test('a matching clock, percentages and plan do not identify a principal', () => {
  separate(native,first)
  const active = {...first,limits:[limit('5-hour window',.08,17940),{...week,percent:.66}]}
  for (const principalId of [undefined, '', 'a'.repeat(63), 'c'.repeat(64), [first.providerId.slice(13)]])
    separate({...native,principalId,accountName:first.providerId},active)
  const unused = {...native,limitsFetchedAt:at(-3),limits:[limit('5h window',0,17997),limit('Weekly (7-day)',0,604797)]}
  separate(unused,active)
  separate({...native,limits:[limit('5h window',0,17945),week]},first)
})
const cli = {...native, principalId:first.providerId.slice(13), tierLabel:'Business Standard'}
test('an exact principal collapses one read-only mirror even across polls, reorders and clock drift', () => {
  const changed = {...first,limits:[limit('5-hour window',.95,7000),limit('7-day window',.92,32000)]}
  for (const seat of [first,changed]) {
    const rows = [second,cli,seat], copy = structuredClone(rows)
    assert.deepEqual(subscriptionCards(rows),[second,seat])
    assert.deepEqual(subscriptionCards(rows.slice().reverse()),[seat,second])
    assert.deepEqual(rows,copy)
  }
  const premium = {...native,principalId:second.providerId.slice(13),tierLabel:'Business Premium',limits:[week]}
  assert.deepEqual(subscriptionCards([premium,first,second]),[first,second])
})
test('a missing, disabled, ambiguous or wrong-provider identity is not a duplicate', () => {
  assert.deepEqual(subscriptionCards([cli,second]),[cli,second])
  for (const change of [{readOnly:false},{readOnly:1},{credentialProvider:'gemini'},{providerId:'not-a-hermes-seat'}])
    separate(cli,{...first,...change})
  const both=[first,cli,{...first}]
  assert.deepEqual(subscriptionCards(both),both)
  const conflicting=[first,cli,{...cli}]
  assert.deepEqual(subscriptionCards(conflicting),conflicting)
})
test('keep native balances, actions, richer windows and specific plan evidence on their owner', () => {
  for (const change of [{balance:{}},{spend:{}},{resetCredits:{available:1}},{authHelpText:'Sign in'},
      {usageStatusText:'Unavailable'},{tierLabel:'Pro 500'},{limits:[...cli.limits,{label:'Spend limit',percent:.2}]}]) {
    const owner={...cli,...change}
    assert.deepEqual(subscriptionCards([second,owner,first]),[second,owner])
  }
  for (const change of [{limitsStale:true},{limitsFetchedAt:at(-4000)},{limits:[]}])
    assert.deepEqual(subscriptionCards([second,cli,{...first,...change}]),[second,cli])
})
test('a native spending cap or named model window is not redundant even at equal window counts', () => {
  for (const special of [{label:'Spend limit',percent:.2},{...week,title:'Model Weekly'},limit('24h window',.2,900)]) {
    const owner = {...cli,limits:[week,special]}
    assert.deepEqual(subscriptionCards([owner,first]),[owner])
  }
})
test('split native accounts keep every action, omit only a proven mirror, never copy the active ID', () => {
  const accounts=[{id:'left',principalId:cli.principalId,plan:cli.tierLabel},{id:'right',plan:'Business'}]
  const multi={...cli,accounts}
  assert.deepEqual(subscriptionCards([multi,first,second]),[multi,second])
  delete accounts[0].principalId
  assert.deepEqual(subscriptionCards([multi,first,second]),[multi,first,second])
})
test('the provider total remains visible once, never as usage for a particular seat', () => {
  const usage = {subscribedProviders:[native,first,second]}
  const root = {providers:[first,second], providerTokens:p => {assert.equal(p,native);return '701 today'}}
  const total = index => codexProviderTotal(index)
  globalThis.root=root; globalThis.usage=usage
  assert.deepEqual(root.providers.map((_,i)=>total(i)), ['', 'Codex total · 701 today'])
  assert.equal(codexSummaryOwner(1),native)
  assert.equal(codexSummaryOwner(0),null)
  root.providers.reverse()
  assert.equal(codexSummaryOwner(1),native)
  assert.equal(codexSummaryOwner(0),null)
  root.providers=[second,first,native]
  assert.deepEqual(root.providers.map((_,i)=>total(i)),['','',''])
  usage.subscribedProviders=[first,second];root.providers=[second,first]
  assert.equal(total(1),'')
})
'''

if __name__ == '__main__':
    script = '\n'.join(functions()) + '\n' + TEST
    sys.exit(subprocess.run(['node', '-'], text=True, input=script).returncode)
