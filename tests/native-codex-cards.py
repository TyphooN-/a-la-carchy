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
test('first use between polls does not create a third card in either polling order', () => {
  const rows = [second,native,first], copy = structuredClone(rows)
  assert.deepEqual(subscriptionCards(rows),[second,first])
  assert.deepEqual(subscriptionCards(rows.slice().reverse()),[first,second])
  const early = {...native,limitsFetchedAt:at(-300),limits:[week,first.limits[0]]}
  const late = {...first,limitsFetchedAt:at(-55),limits:[limit('5-hour window',.08,17940),{...week,percent:.66}]}
  assert.deepEqual(subscriptionCards([late,early,second]),[late,second])
  assert.deepEqual(rows, copy)
})
test('two unused sliding sessions still show only the two verified seats', () => {
  const cli = {...native,limits:[limit('5h window',0,17945),week]}
  assert.deepEqual(subscriptionCards([cli,first,second]), [first,second])
})
test('a blank native Business display with two full windows is a summary, not a third plan', () => {
  const cli = {...native,limitsFetchedAt:at(-3),limits:[limit('5h window',0,17997),limit('Weekly (7-day)',0,604797)]}
  const active = {...first,limits:[limit('5-hour window',1,3600),{...week,percent:.82}]}
  assert.deepEqual(subscriptionCards([active,second,cli]),[active,second])
  assert.deepEqual(subscriptionCards([cli]),[cli])
  for (const changes of [{tierLabel:'Pro'}, {accounts:[{id:'work'}]}, {usageStatusText:'Unavailable'},
      {limitsStale:true}, {limitsFetchedAt:at(-4000)}, {authHelpText:'Sign in'}, {balance:{}},
      {limits:[cli.limits[0],limit('Weekly (7-day)',.01,604797)]},
      {limits:[cli.limits[0],limit('Weekly (7-day)',0,523800)]}]) separate({...cli,...changes},active)
  const unavailable = {...active,limitsStale:true}
  assert.deepEqual(subscriptionCards([unavailable,cli]),[unavailable,cli])
})
test('disagreement in weekly consumption must not be mistaken for polling latency', () => {
  separate(native,{...first,limits:[first.limits[0],{...week,percent:.02}]})
  separate({...native,limitsFetchedAt:at(-4000),limits:[week,first.limits[0]]},first)
})
test('an ordinary matching pair survives asynchronous percentage updates', () => {
  const active = {...first,limits:[limit('5-hour window',.12,17940), week]}
  assert.deepEqual(subscriptionCards([native,active,second]), [active,second])
})
test('matching resets cannot override a different plan or an unverified provider', () => {
  const active = {...first,limits:[limit('5-hour window',.12,17940), week]}
  for (const slot of [active, first]) {
    separate({...native,tierLabel:'Pro'},slot)
    separate({...native,tierLabel:'Business Premium'},slot)
    separate(native,{...slot,providerId:'not-a-hermes-seat'})
    separate(native,{...slot,readOnly:1})
  }
  assert.deepEqual(subscriptionCards([{...native,tierLabel:'team'},active]),[active])
  assert.deepEqual(subscriptionCards([{...native,tierLabel:'Pro'},{...active,tierLabel:'pro'}]),
    [{...active,tierLabel:'pro'}])
})
test('same weekly clock alone, equal labels or similar percentages cannot hide a different account', () => {
  separate(native,{...first,limits:[limit('5-hour window',.08,17700),week]})
  separate(native,{...first,limits:[limit('5-hour window',0,15700),week]})
  separate({...native,limits:[week,limit('5h window',.08,17200)]},first)
  separate({...native,limits:[week,limit('5h window',.08,18060)]},first)
  separate(native,{...first,limits:[first.limits[0],limit('7-day window',.65,523815)]})
  separate(native,{...first,limits:[first.limits[0],{...week,percent:.75}]})
  separate({...native,limits:[week]},first)
  separate(native,{...first,limits:[week]})
  assert.deepEqual(subscriptionCards([native,second]),[native,second])
})
test('incomplete, stale, ambiguous or independently actionable data stays visible', () => {
  for (const changes of [{limitsStale:true},{limitsFetchedAt:at(-3600)},{limitsFetchedAt:0},
      {limits:[week,week]},{limits:[{...week,resetsAt:''},native.limits[1]]},
      {accounts:[{id:'other'}]},{resetCredits:{available:1}},{balance:{}},{spend:{}},
      {usageStatusText:'Unavailable'},{authHelpText:'Sign in'}]) separate({...native,...changes},first)
  for (const changes of [{limitsStale:true},{limitsFetchedAt:at(-3600)}, {readOnly:false},
      {credentialProvider:'gemini'}, {limits:[{...first.limits[0],percent:null},week]}])
    separate(native,{...first,...changes})
  const both = [first,native,{...first,providerId:second.providerId}]
  assert.deepEqual(subscriptionCards(both),both)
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
