// Exercise the actual clone's QML functions, not an independent token calculator.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const crypto = require('node:crypto')
const {test} = require('node:test')
const plugin = process.argv[2]
const entry = JSON.parse(fs.readFileSync(`${plugin}/manifest.json`, 'utf8')).entryPoints.barWidget
assert.match(entry, /^(?:\w+\/)?\w+\.qml$/)
const dir = path.dirname(path.join(plugin,entry))
const read = name => fs.readFileSync(name === 'Panel' ? path.join(plugin,entry) : `${dir}/${name}.qml`, 'utf8')

test('the shell loads the panel and siblings from one versioned directory', () => {
  assert.match(entry, /^ui_[a-f0-9]{16}\/Panel\.qml$/)
  assert.ok(fs.existsSync(`${dir}/assets`))
  assert.ok(fs.existsSync(`${dir}/CalendarClock.py`))
  assert.ok(!fs.existsSync(`${plugin}/Panel.qml`))
})

function body(src, name) {
  const i = src.indexOf(`\n  function ${name}(`)
  assert.notEqual(i, -1, name)
  let end = src.indexOf('\n', i + 1)
  if (!src.slice(i, end).endsWith('}')) end = src.indexOf('\n  }', end) + 4
  return src.slice(i, end)
}
const a = 'codex-hermes-' + 'a'.repeat(64)
const b = 'codex-hermes-' + 'b'.repeat(64)
const settings = {hermesPlanLabels: {[a]: 'Business Standard', [b]: 'Business Premium'}}
const entries = [a,b].map(id => ({id, name:`Codex (Hermes ${id.slice(13,21)})`, principalId:id.slice(13), provider:'openai-codex',quota:'codex'}))
const generation = crypto.createHash('sha256').update(JSON.stringify(entries)).digest('hex')
const inventory = {contract:'hermes-credential-inventory/1', schemaVersion:1, entries, generation}
const now = Date.now()
const limit = (label, percent, ms) => ({label,percent,resetsAt:new Date(now+ms).toISOString()})
const week = limit('7-day window',.37,86400000)
const session = limit('5-hour window',.87,3600000)
const slot = (id, tierLabel) => ({id, name:'Codex (Hermes)', ready:true, tierLabel, inventoryGeneration:generation,
  readOnly:true, schemaVersion:1, principalId:id.slice(13), credentialProvider:'openai-codex',
  limits:id===a?[session,{...week,percent:.43}]:[week], limitsFetchedAt:now,limitsStale:false, hasPromptStats:false, hasLocalStats:false})
const panel = (opts=settings) => {
  const c = vm.createContext({settings:opts, syncEnabled:false, syncDir:'', syncEffectiveDeviceId:'desk',
    syncRevision:0, aggregateData:null, agents:[], home:'/home/test', providerOrder:[a,b],
    hermesInventory:inventory,quotaNowMs:now,nowMs:now})
  c.root = c.usage = c
  const main = read('Main')
  const funcs = 'numberValue providerEnabled displayProvider providerHasData providerHasSubscription balanceValue spendValue syncConfigured syncedStatsFor localTranscript dailyStats dateString recentDateStrings tokenCount datedTokens tokenSummary emptyTokenBucket modelWordCase friendlyModelName accountLines localSnapshot providerSnapshot snapshotCounters cloneValue aggregateSnapshots safeDeviceId combineNumber combineModelTokens setting updateCommand'
  const optional = 'presentationOnly displayTier hermesId hermesDigest validateHermesInventory hermesEntry hermesRecordAdmitted hermesCleanRecord hermesQuotaFresh accountHeading subscriptionCards mirrorsQuota codexTier codexSeat'
  const names = funcs.split(' ').concat(['orderedProviders','lineId'],optional.split(' ').filter(k => main.includes(`function ${k}(`)))
  const source = read('Panel')
  const helpers = 'planLabel removable launches supportsSignIn defaultIdFor limitWindows limitWindow windowTitle windowSpanMs windowIsLong'.split(' ')
  vm.runInContext(names.map(k => body(main, k)).concat(helpers.map(k => body(source,k))).join('\n'), c)
  if (c.validateHermesInventory) c.hermesInventoryIndex = c.validateHermesInventory(inventory)
  return c
}
const label = (rec, c=panel()) => c.planLabel(c.accountLines([c.displayProvider(rec)])[0])
test('saved tier overrides only an identified read-only Hermes Codex row', () => {
  assert.equal(label(slot(a, 'team')), 'Business Standard')
  assert.equal(label(slot(b, 'Hermes')), 'Business Premium')
  assert.equal(label({id:'codex', tierLabel:'business'}), 'Business')
  for (const change of [{schemaVersion:'1'},{readOnly:1},{principalId:b.slice(13)},
    {id:'codex-hermes-a'},{credentialProvider:'xai-oauth'}, {principalId:undefined}]) {
    assert.equal(panel().displayProvider({...slot(a, 'team'), ...change}),null)
  }
  for (const map of [undefined, {[a]:'other'}, {[a]:['Business Standard']}, {[b]:'Business Premium'}])
    assert.equal(label(slot(a, 'team'), panel({hermesPlanLabels:map})), 'Team')
})
const counts = (id, n) => ({id, ready:true, schemaVersion:1, hasLocalStats:true, hasPromptStats:true,
  todayTotalTokens:n, totalSessions:1, recentDays:[{date:panel().dateString(new Date()),messageCount:n}],
  modelUsage:{sample:{inputTokens:2*n}}})
const reserved = [a,b,'codex-hermes-legacy','hermes-credential-grok','hermes-token-accounting','local-router','local-transcripts','hermes-codex']
const bogus = reserved.map(id => ({...slot(id,'team'), ...counts(id, 999)}))
const native = [counts('codex', 17), counts('local', 11), counts('hermes', 5)]
test('standalone Codex uses its own verified label, never an ordinal, window or email', () => {
  const c = panel()
  const cli = {...native[0],tierLabel:'Business',principalId:a.slice(13),limits:[session,week],limitsFetchedAt:now}
  const before = JSON.stringify(cli)
  assert.equal(label(cli,c),'Business Standard')
  assert.equal(label({...cli,principalId:b.slice(13)},c),'Business Premium')
  assert.equal(label({...cli,principalId:b.slice(13),tierLabel:'Pro 200'},c),'Pro 200')
  for (const principalId of [null,undefined,'a'.repeat(63),'c'.repeat(64),[a.slice(13)]])
    assert.equal(label({...cli,principalId,accountName:a},c),'Business')
  for (const labels of [{}, {[a]:['Business Premium']}, Object.create({[a]:'Business Premium'}), {[a]:'<b>Plus</b>'}])
    assert.equal(label(cli,panel({hermesPlanLabels:labels})),'Business')
  assert.equal(label({...cli,id:'claude'},c),'Business')
  assert.equal(JSON.stringify(cli),before)
  c.agents = [{record:cli}]
  const wire = JSON.stringify(c.localSnapshot())
  assert.ok(!wire.includes(cli.principalId) && !wire.includes('Business') && !wire.includes('principalId'))
  assert.equal(JSON.parse(wire).providers.codex.todayTotalTokens,17)
})
test('Codex account lines keep independent plans and controls after reordering', () => {
  const c=panel(), accounts=[a,b].map((id,i)=>({id:'row'+i,plan:'Business',principalId:id.slice(13),limits:[week]}))
  const cli={...native[0], tierLabel:'Business',principalId:a.slice(13),accounts}
  const lines=()=>c.accountLines([c.displayProvider(cli)])
  assert.deepEqual(Array.from(lines(),c.planLabel),['Business Standard','Business Premium'])
  accounts.reverse()
  assert.deepEqual(Array.from(lines(),c.planLabel),['Business Premium','Business Standard'])
  assert.equal(lines()[0].account,accounts[0])
  assert.equal(lines()[0].limits,accounts[0].limits)
  delete accounts[0].principalId
  assert.equal(c.planLabel(lines()[0]),'Business')
  assert.equal(c.tokenSummary([c.displayProvider(cli)]).today,17)
})
test('explicit Codex plan names do not depend on a configured Hermes seat', () => {
  for (const [tierLabel, expected] of [['business_standard','Business Standard'],['business_premium','Business Premium'],
    ['self_serve_business_prolite','Business Premium'],['team','Business'],['prolite','Pro 100'],['promax','Pro 500'],
    ['plus','Plus'],['edu_plus','Edu Plus'],['Enterprise (Automation)','Enterprise (Automation)'],['Free','Free'],['Go','Go']])
    assert.equal(label({id:'codex',tierLabel}),expected)
  assert.equal(label(slot(a,'plus')),'Plus')
  assert.equal(label({id:'codex',tierLabel:'self_serve_business_usage_based',principalId:a.slice(13)}),'Business Standard')
  assert.equal(label({id:'codex',tierLabel:'self_serve_business_usage_based'}),'Business')
})
function check(c, providers) {
  const {today,week,recorded} = c.tokenSummary(providers)
  assert.deepEqual([today,week,recorded],[33,33,66])
}
test('quota rows, router observations and managed mirrors never enter native totals', () => {
  const c = panel()
  const before = JSON.stringify(bogus)
  const projected = bogus.map(x => c.displayProvider(x)).filter(Boolean)
  check(c, [...native.map(x => c.displayProvider(x)), ...projected])
  assert.equal(projected.length,2)
  assert.ok(projected.every(p => !p.hasLocalStats && !p.hasPromptStats && p.totalSessions===0 && p.limits.length))
  assert.equal(JSON.stringify(bogus),before)
})
test('sync exports owners only; older shadow records cannot be ingested twice', () => {
  const c = panel()
  c.agents = [...native,...bogus].map(record => ({record}))
  const wire = JSON.stringify(c.localSnapshot())
  const snapshot = JSON.parse(wire)
  const owners = native.map(x => x.id).sort()
  assert.deepEqual(Object.keys(snapshot.providers).sort(), owners)
  assert.ok(!wire.includes('Business') && !wire.includes(a))
  for (const x of bogus) snapshot.providers[x.id] = c.providerSnapshot(x)
  c.aggregateData = c.aggregateSnapshots([snapshot]); c.syncEnabled=true; c.syncDir='shared'
  assert.deepEqual(Object.keys(c.aggregateData.providers).sort(),owners)
  check(c, Object.values(c.aggregateData.providers))
  check(c, c.agents.map(x => c.displayProvider(x.record)).filter(Boolean))
})
test('inventory, not arrival order, sets names; stale, orphaned and unsupported identities are refused', () => {
  const c=panel()
  assert.equal(c.displayProvider(slot(b,'Hermes')).providerName,'Codex 2 (Hermes)')
  assert.equal(c.displayProvider(slot(a,'team')).providerName,'Codex 1 (Hermes)')
  assert.equal(c.displayProvider({...slot(b,'Hermes'),inventoryGeneration:'0'.repeat(64)}),null)
  c.hermesInventoryIndex=c.validateHermesInventory({...inventory,entries:entries.slice().reverse()})
  assert.equal(c.displayProvider(slot(a,'team')),null)
})
test('Gemini is an inventory-backed account, not a quota, usage owner or router', () => {
  const c = panel()
  function entry(key, provider, label) {
    const principalId = key.repeat(64)
    return {id:'hermes-credential-' + principalId, name:`${label} (Hermes ${principalId.slice(0,8)})`,
      principalId, provider, quota:'unavailable'}
  }
  const grok = entry('c','xai-oauth','Grok')
  const gem = entry('d','gemini','Google AI Studio')
  const second = entry('e','gemini','Google AI Studio')
  function publish(extra) {
    const all = [...entries, grok, gem, ...extra]
    c.hermesInventory = {...inventory, entries:all, generation:crypto.createHash('sha256').update(JSON.stringify(all)).digest('hex')}
    c.hermesInventoryIndex = c.validateHermesInventory(c.hermesInventory)
  }
  const record = e => ({...slot(a,'team'), ...counts(e.id,999), principalId:e.principalId,
    credentialProvider:e.provider, inventoryGeneration:c.hermesInventory.generation,
    name:'untrusted', accountName:'untrusted', authHelpText:'untrusted', accounts:[{id:'untrusted'}]})
  publish([])
  const raw = record(gem)
  const p = c.displayProvider(raw)
  assert.ok(p, 'verified Gemini account missing')
  assert.ok(p.readOnly && c.providerHasData(p) && c.providerHasSubscription(p))
  assert.equal(p.iconId,'hermes-gemini')
  for (const suffix of ['', '-light']) assert.ok(fs.existsSync(`${dir}/assets/${p.iconId}${suffix}.svg`))
  assert.equal(c.planLabel(p),'Google AI Studio API')
  assert.equal(p.limits.length,0); assert.equal(c.limitWindows(p).length,0)
  assert.match(p.usageStatusText,/^Quota unavailable/)
  assert.ok(!JSON.stringify(p).includes('untrusted'))
  assert.ok(!p.hasLocalStats && !p.hasPromptStats && !p.todayTotalTokens && !p.totalSessions)
  assert.ok(!c.removable(p) && !c.launches(p) && !c.supportsSignIn(p) && !c.defaultIdFor(p))
  const codex = [b,a].map(id => c.displayProvider({...slot(id,'team'),inventoryGeneration:c.hermesInventory.generation}))
  const cards = c.orderedProviders(c.accountLines(c.subscriptionCards([p,...codex])))
  assert.deepEqual(Array.from(cards,x=>x.providerName),['Codex 1 (Hermes)','Codex 2 (Hermes)','Gemini (Hermes)'])
  check(c,[...native.map(x=>c.displayProvider(x)),...cards])
  c.agents = [...native,raw].map(record => ({record}))
  assert.ok(!JSON.stringify(c.localSnapshot()).includes('hermes-credential-'))
  assert.equal(c.displayProvider(record(grok)),null)
  for (const change of [{schemaVersion:2},{readOnly:false},{principalId:grok.principalId},
    {credentialProvider:'openai-codex'},{id:second.id},{inventoryGeneration:generation}])
    assert.equal(c.displayProvider({...raw,...change}),null)
  publish([second])
  assert.equal(c.displayProvider(raw),null)
  assert.equal(c.displayProvider(record(second)).providerName,'Gemini 2 (Hermes)')
  assert.equal(c.displayProvider(record(gem)).providerName,'Gemini 1 (Hermes)')
})
test('all providers use compact quota bars with the percentage on hover only', () => {
  const row = read('Panel').match(/component CompactLimit: Item \{[\s\S]*?\n  \}/)[0]
  assert.doesNotMatch(row, /% (?:used|left)|allowanceText\(|compactLeft|showQuota/)
  assert.match(row, /text: compact.window \? root.windowDisplayTitle\(compact.window.title\) : ""/)
  assert.match(row, /anchors.right: compactValue.left/)
  assert.match(row, /value: compact.window \? compact.window.percent : -1/)
  assert.match(row, /text: compact.resetMs > 0 \? root.formatDuration\(compact.resetMs\) : ""/)
  assert.match(row, /compactHover.hovered[\s\S]*agents.windowUsedResets[\s\S]*\.arg\(used\)/)
})
test('weekly-only Premium is read-only and never shows an assumed five-hour quota',() => {
  const c=panel(), p=c.displayProvider(slot(b,'Hermes'))
  assert.equal(c.removable(p),false); assert.equal(c.launches(p),false)
  assert.equal(c.supportsSignIn(p),false); assert.equal(c.defaultIdFor(p),'')
  const windows=c.limitWindows(p)
  assert.equal(windows.length,1); assert.equal(windows[0].title,'Weekly')
  assert.equal(windows[0].percent,.37)
  assert.equal(c.limitWindow('7-day window',1,week.resetsAt).percent,1)
  assert.equal(c.limitWindow('7-day window',0,week.resetsAt).percent,0)
  assert.equal(c.limitWindows({...p,limitsStale:true}).length,0)
  c.quotaNowMs=now+1900000
  assert.equal(c.limitWindows(p).length,0)
})
test('saved order, distinct accounts and native counters survive hiding redundant quota cards',() => {
  const c=panel(), p=c.displayProvider(slot(b,'Hermes')),s=c.displayProvider(slot(a,'team'))
  const cli=c.displayProvider({...native[0],principalId:a.slice(13),limits:[session, week],tierLabel:'Business',limitsFetchedAt:now})
  const list=[p,s,cli]
  const shown=() => Array.from(c.orderedProviders(c.subscriptionCards(list)),x=>x.providerId)
  assert.deepEqual(shown(),[a,b]);c.providerOrder=[b,a];assert.deepEqual(shown(),[b,a])
  assert.equal(c.tokenSummary(list).today,17)
  cli.limits=[session,limit('7-day window',.43,86430000)]; assert.deepEqual(shown(),[b,a])
  cli.limits=[week]; assert.deepEqual(shown(),[b,a])
  cli.limits=[session,week];s.limitsStale=true;assert.deepEqual(shown(),[b,'codex'])
  s.limitsStale=false;delete cli.principalId;assert.deepEqual(shown(),[b,a,'codex'])
})
test('router has a separate heading and optional samples never become fake values', () => {
  const view = read('Panel')
  assert.match(view, /PanelSeparator \{\s+visible: root.indexShown && !!usage.routerStats[\s\S]*objectName: "routerHeading"[\s\S]*LocalStatistics \{/)
  const local = read('LocalStatistics')
  const week = {totalTokens:30, inputTokens:21, outputTokens:9, recordedDays:1, elapsedDays:2}
  const c = vm.createContext({provider:{calendarWeek:week}, nowMs:Date.now(),
    Commons:{I18n:{t:k=>k, tn:k=>k, formatNumber:String}}})
  vm.runInContext('String.prototype.arg=function(v){return this+":"+v};\n' +
    ['numeric','valueText','ageText','mondayDate','formatStatus','formatTokenCount']
      .filter(k=>local.includes(`function ${k}(`)).map(k=>body(local,k)).join('\n'),c)
  const partial = c.formatStatus()
  assert.match(partial, /observed:30:21:9/)
  assert.doesNotMatch(partial, /router\.(title|samples|lastSample)/)
  week.samples = 0
  assert.match(c.formatStatus(), /router.samples:0/)
  week.samples = 29
  assert.match(c.formatStatus(), /router.samples:29/)
})
test('another filename cannot impersonate an owner', () => {
  const c = vm.createContext({root:{agentId:a}})
  vm.runInContext(body(read('Agent'),'clear') + body(read('Agent'),'parse'), c)
  c.root.clear=c.clear
  c.parse(JSON.stringify(slot(a, 'team')))
  assert.equal(c.root.record.id,a)
  c.parse(JSON.stringify(native[0]))
  assert.equal(c.root.record,null)
})

test('provider counts and router detail never create an owner', () => {
  const c = panel()
  const source = read('Panel')
  c.formatTokenCount = String
  c.enabledProviders = [...native,...bogus].map(x => c.displayProvider(x)).filter(Boolean)
  vm.runInContext(['recordedCount','providerTokens','routerToday'].map(k => body(source,k)).join('\n'), c)
  const partitions = [false,true].map(local => c.tokenSummary(c.enabledProviders.filter(p => !p.readOnly && (p.providerId==='local')===local)))
  assert.deepEqual(partitions.map(t=>[t.today,t.week,t.recorded]), [[22,22,44],[11,11,22]])
  assert.equal(c.providerTokens({providerId:'codex'}),'17 today · 17 last 7 days · 34 recorded')
  assert.equal(c.providerTokens({providerId:'codex', account:{}}),'')
  assert.equal(c.providerTokens({providerId:a, readOnly:true}),'')
  const day = c.dateString(new Date())
  const sample = {id:'local',readOnly:true,hasLocalStats:true,todayTokensByModel:{small:2,large:5},
    recentDays:[{date:day,messageCount:7,recorded:true}]}
  assert.equal(c.routerToday(sample,day),'Today: large 5 · small 2')
  assert.equal(c.routerToday(sample,'2000-03-01'),'Today: not observed')
  assert.equal(c.routerToday({...sample,id:'gemini'},day),'')
  check(c,c.enabledProviders)
})

test('studios preserve current launchers and forward the chosen target to Plugin and App', () => {
  const c = panel()
  c.Quickshell = {env:() => ''}
  vm.runInContext(body(read('Panel'),'starterCommand'),c)
  const target = ['--agent','codex','--account','2']
  for (const kind of ['theme','game']) {
    assert.deepEqual([...c.starterCommand(kind,target)],['omarchy-studio',...target,'--new',kind])
  }
  for (const kind of ['plugin','app']) {
    const args = [...c.starterCommand(kind,target)]
    assert.deepEqual(args.slice(0,6),['omarchy-agent',...target,'--pick'])
    assert.equal(args.at(-2),'--prompt')
    assert.ok(args.at(-1).includes(`omarchy-make-${kind}`))
    assert.deepEqual([...c.starterCommand(kind,[])].slice(0,2),['omarchy-agent','--pick'])
    assert.equal(args.includes('--new'),false)
  }
})

function barLabel(cell, showTokensToday=true, vertical=false) {
  const binding = read('Panel').match(/labelText: ([^\n]+\n\s*\? [^\n]+)/)[1]
  const formatTokenCount = vm.runInNewContext(`(${body(read('Main'),'formatTokenCount')})`, {
    I18n: {formatNumber: (n, digits=0) => n.toFixed(digits)}
  })
  return vm.runInNewContext(binding, {
    root: {showTokensToday}, vertical, calendar:{allToday:cell}, usage: {tokenTotals: {today:18900000}, formatTokenCount}
  })
}
test('bar shows only the formatted daily count beside the icon', () => {
  const label = (value, enabled, vertical) => barLabel({value,partial:false},enabled,vertical)
  assert.equal(barLabel({value:32280000,partial:true}),'32.3M+')
  assert.equal(barLabel(null),'')
  assert.equal(label(127100000),'127.1M')
  for (const [n,expected] of [[999,'999'],[1000,'1.0K'],[999949,'999.9K'],[999950,'1.0M'],
    [1000000,'1.0M'],[999950000,'1.0B'],[1000000000,'1.0B'],[999950000000,'1.0T'],[1250000000000,'1.3T']]) {
    assert.equal(label(n),expected)
  }
  assert.equal(label(0),'0')
  assert.equal(label(null),'')
  assert.equal(label(127000000,false),'')
  assert.equal(label(127000000,true,true),'')
})

test('the closed bar keeps both local file watches without opening or refreshing providers', () => {
  const ui=read('Panel')
  const active=ui.match(/id: calendar\n    active: (.*)/)[1]
  const visible=ui.match(/panelVisible: (.*)/)[1]
  for (const enabled of [true,false]) {
    const ctx={root:{opened:false,historyPriming:false,showTokensToday:enabled},button:{vertical:false},panel:{visible:false}}
    ctx.calendar={active:vm.runInNewContext(active,ctx)}
    assert.equal(ctx.calendar.active,enabled)
    assert.equal(vm.runInNewContext(visible,ctx),enabled)
  }
})

test('worker delivers the same All day to the bar on every tab and discards yesterday', () => {
  const src=read('ObservedCalendar'), day='2026-12-31', time=Date.parse('2027-01-01T04:59:40Z')
  const clock={state:'ready',timezone:'America/New_York',localCalendarAligned:true,
    keys:{day,week:'2026-12-28',month:'2026-12',year:'2026'},observedAt:'2027-01-01T04:59:39Z',expiresAt:'2027-01-01T05:00:00Z'}
  const local={id:'local',readOnly:true,hasLocalStats:true,recentDays:[{date:day,recorded:true,messageCount:16940000}]}
  const date=class extends Date {static now(){return time}}
  let reply
  const worker={sendMessage:r=>{reply=r}}, context=vm.createContext({WorkerScript:worker,Date:date})
  vm.runInContext(fs.readFileSync(`${dir}/HistoryWorker.js`,'utf8'),context)
  // Public aggregate fixture at the already-validated worker selection boundary.
  const cloud={data:{timezone:clock.timezone,observedAt:clock.observedAt,
    sources:[0,1].map(()=>({id:'synthetic',provider:'codex',profile:'default',counts:{total_tokens:90000000,input_tokens:1},
      coverage:{events:{delta:0,measured_zero:0,gap:0}}})),
    buckets:{day:[{key:day,sources:[{counts:{total_tokens:15340000,input_tokens:1}}]}],week:[],month:[],year:[]}}}
  context.cachedReport=cloud
  const q=vm.createContext({calendarClock:clock,usageDay:day,active:true,loading:false,cloudObservedHistory:cloud,
    revision:5,selection:2,days:JSON.stringify(local),worker:{sendMessage:m=>worker.onMessage(m)},
    Date:date,allToday:null,prepared(){},emptyView:{},calendarGeneration:1,refreshCalendarClock(){}})
  q.root=q
  vm.runInContext(['sendSelection','clearView'].map(n=>body(src,n)).join('\n'),q)
  const receive=vm.runInContext('('+src.match(/onMessage: (message => \{[\s\S]*?\n    \})/)[1]+')',q)
  const select=(mode,metric='total_tokens',grain='day')=>{
    Object.assign(q,{mode,metric,grain});q.sendSelection();receive(reply);return q.view.periods.day
  }
  const all=select('combined')
  assert.deepEqual([all.value,all.partial],[32280000,true])
  assert.equal(barLabel(q.allToday),'32.3M+')
  assert.equal(select('cloud').value,15340000)
  assert.equal(select('local').value,16940000)
  assert.equal(select('cloud','input_tokens','year').value,1)
  assert.equal(q.allToday.value,all.value)
  assert.equal(barLabel(q.allToday),'32.3M+')
  receive({...reply,selection:1,today:null});receive({...reply,revision:4,today:null})
  assert.equal(q.allToday.value,all.value)
  context.cachedReport=null;select('cloud');assert.equal(barLabel(q.allToday),'16.9M+')
  local.recentDays[0].messageCount=0;q.days=JSON.stringify(local);select('local');assert.equal(barLabel(q.allToday),'0+')
  q.days='';select('combined');assert.equal(barLabel(q.allToday),'')
  context.cachedReport=cloud;select('combined');assert.equal(barLabel(q.allToday),'15.3M+')
  q.usageDay='2027-01-01'
  vm.runInContext(src.match(/\n  onUsageDayChanged: (\{[\s\S]*?\n  \})/)[1],q)
  receive(reply);assert.equal(barLabel(q.allToday),'')
})

test('Agents title, activity and actions stay above history without the debug breakdown', () => {
  const ui = read('Panel')
  assert.equal(/recordedTokenHeader|Recorded tokens|recordedLine\(/.test(ui),false)
  const order = ['id: hero\n','meta: root.heroPhrase','id: addButton\n','id: panelFlick\n','id: observedHistorySection\n']
  const positions = order.map(marker => ui.indexOf(marker))
  assert.ok(positions.every((pos,i) => pos >= 0 && (!i || pos > positions[i-1])), positions.join(', '))
})

test('closing releases the worker report but keeps the painted chart across a clock refresh', () => {
  const src = read('ObservedCalendar')
  const day = '2026-12-29', now = Date.parse(day+'T12:00:00Z')
  const displayClock = {timezone:'UTC',keys:{day},localCalendarAligned:true,
    observedAt:day+'T11:59:00Z',expiresAt:day+'T11:59:45Z'}
  const painted = {metric:'total_tokens',grain:'day',mode:'combined',selectionError:false,bars:[{value:11}]}
  const sent = []
  const c = vm.createContext({view:painted,emptyView:{selectionError:true},displayClock,
    metric:painted.metric,grain:painted.grain,mode:painted.mode,usageDay:day,calendarClock:displayClock,
    calendarGeneration:0,revision:1,selection:1,loading:false,active:false,
    cloudObservedHistory:{state:'observed',data:{timezone:'UTC'}},
    worker:{sendMessage:msg=>sent.push(msg)},expiry:{stop(){}},Date:{now:()=>now,parse:Date.parse},
    Qt:{callLater(){}}})
  vm.runInContext(['load','requestView','sendSelection'].map(k=>body(src,k)).join('\n'),c)
  const closing = src.match(/\n  onActiveChanged: (\{[\s\S]*?\n  \})/)[1]
  vm.runInContext(closing,c)
  assert.equal(c.view,painted)
  assert.equal(c.cloudObservedHistory.state,'observed')
  assert.equal(c.calendarClock,null)
  assert.equal(sent[0].type,'clear')
  assert.equal(c.revision,2)
  vm.runInContext(['canReuse','clearView'].map(k=>body(src,k)).join('\n'),c)
  c.active = true
  c.load('new projection')
  c.requestView()
  assert.equal(c.view,painted)
  assert.equal(c.canReuse(now),true)
  assert.equal(c.canReuse(Date.parse(displayClock.observedAt)-1),false)
  c.displayClock = {...displayClock,localCalendarAligned:false}
  assert.equal(c.canReuse(now),false)
  assert.equal(c.canReuse(Date.parse(displayClock.expiresAt)-1),true)
  c.displayClock = displayClock
  for (const [key,value] of [['mode','local'],['mode','cloud'],['usageDay','2026-12-30'],['metric','input_tokens'],['grain','week']]) {
    const old = c[key]; c[key] = value
    assert.equal(c.canReuse(now),false,key)
    c[key] = old
  }
  c.load('')
  assert.equal(c.view,c.emptyView)
  assert.equal(c.displayClock,null)
})

test('calendar is wired to the staged worker, missing data is unknown and local is total-only', () => {
  const ui = read('Panel'), clock = read('ObservedCalendar')
  for (const id of ['observedHistory','historyChart','observedHistoryBar']) {
    assert.ok(ui.includes(`objectName: "${id}"`), id)
  }
  assert.ok(ui.indexOf('objectName: "routerHeading"') < ui.indexOf('id: providerSections'))
  assert.match(ui,/hermes-token-accounting\/successor\/history\.json/)
  assert.match(clock,/root\.active \? root\.historyPath : ""/)
  assert.doesNotMatch(clock,/repeat: true/)
  let reply
  const worker = {sendMessage: value => { reply = value }}
  const c = vm.createContext({WorkerScript:worker})
  vm.runInContext(fs.readFileSync(`${dir}/HistoryWorker.js`,'utf8'),c)
  const send = msg => { worker.onMessage({revision:7,selection:1,...msg});return reply }
  assert.equal(send({type:'load',text:'{"malformed":true}'}).report.state,'malformed')
  const d = new Date(), day = d.toISOString().slice(0,10)
  d.setUTCDate(d.getUTCDate() - (d.getUTCDay()+6)%7)
  const stamp = step => new Date(Date.now()+step).toISOString().replace(/\.\d+Z$/,'Z')
  const lease = {state:'ready',timezone:'UTC',observedAt:stamp(-1000),expiresAt:stamp(30000),
    localCalendarAligned:true,keys:{day,week:d.toISOString().slice(0,10),month:day.slice(0,7),year:day.slice(0,4)}}
  const local = {id:'local',readOnly:true,hasLocalStats:true,recentDays:[{date:day,recorded:true,messageCount:11}]}
  assert.equal(c.fields.length,8)
  assert.equal(c.grains.length,4)
  for (const grain of c.grains) for (const metric of c.fields) {
    assert.ok(ui.includes(`id:"${metric}"`) && ui.includes(`id:"${grain}"`))
    const {view} = send({type:'view',clock:lease,metric,grain,local})
    assert.equal(view.selectionError,false)
    assert.equal(view.bars.length,grain==='year'?5:7)
    assert.equal(view.bars.at(-1).value,metric==='total_tokens'?11:null)
    assert.equal(view.bars.at(-2).value,null)
    assert.equal(view.coverage.cloudKnown,false)
    assert.equal(view.sources.length,0)
  }
  local.recentDays[0].messageCount=0
  assert.equal(send({type:'view',clock:lease,metric:'total_tokens',grain:'day',local}).view.periods.day.value,0)
  for (const mode of ['local','cloud','combined']) {
    const {view} = send({type:'view',clock:lease,metric:'total_tokens',grain:'day',local,mode})
    assert.equal(view.mode,mode)
    assert.equal(view.bars.at(-1).value,mode==='cloud'?null:0)
    assert.equal(view.periods.day.partial,mode!=='local')
    assert.equal(view.state,mode==='cloud'?'unavailable':'zero')
  }
  assert.match(ui,/objectName: "historyMode_" \+ modelData.id/)
  for (const name of ['Local','Cloud','All']) assert.ok(ui.includes(`label:"${name}"`))
  assert.equal(send({type:'view',clock:{...lease,expiresAt:stamp(-5000)},local}).view.bars.length,0)
})
