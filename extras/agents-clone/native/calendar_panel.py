"""Restore the managed chart without making its projection a second token owner."""
import json
from pathlib import Path
import shutil
from textwrap import dedent, indent

from accounts import managed
from router_panel import TOKEN_FORMAT

HERE = Path(__file__).resolve().parent
SHARED = Path(managed.__file__).parent
change = managed.replace_once


def install(target, series):
    # Use exactly the feed validator that the managed widget uses. Keep the
    # large, source-level projection in the worker, not in QML bindings.
    validator = (SHARED / 'history_consumer.js').read_text()
    (target / 'History.js').write_text(validator)
    (target / 'HistoryWorker.js').write_text(validator + '\nvar pinnedSeries = ' + json.dumps(series) + ';\n'
                                            + (HERE / 'HistoryWorker.js').read_text())
    shutil.copyfile(SHARED / 'calendar_clock.py', target / 'CalendarClock.py')
    clock, sep, _ = managed.HISTORY_MAIN.partition('  Timer {\n    id: calendarTick')
    if not sep:
        raise ValueError('expected the managed calendar lease helper')
    clock = change(clock, '  property alias calendarTickTimer: calendarTick\n', '')
    clock = change(clock, '  property alias calendarRefreshTimer: calendarRefresh\n', '')
    clock = change(clock, 'if (calendarRequestActive) return', 'if (!active || calendarRequestActive) return')
    clock = change(clock, '  onCalendarTimezoneChanged: {', '  onCalendarTimezoneChanged: {\n    allToday = null\n    clearView()')
    clock = change(clock, '    calendarClock = payload', '    acceptClock(payload)')
    template = (HERE / 'ObservedCalendar.qml').read_text()
    (target / 'ObservedCalendar.qml').write_text(change(template, '  // CLOCK_HELPER', clock.rstrip()))


def main(text):
    start = text.index('  function formatTokenCount(n) {')
    end = text.index('\n  }', start) + len('\n  }')
    text = change(text, text[start:end], TOKEN_FORMAT)
    text = change(text, '  readonly property var routerStats: {', '''  readonly property var routerStats: routerObservation(routerSample)
  readonly property var routerSample: {''')
    return change(text, 'return routerObservation(JSON.parse(routerFile.text))', 'return JSON.parse(routerFile.text)')


BINDINGS = '''  property string historyMode: "combined"
  property string cloudMetric: "total_tokens"
  readonly property string historyMetric: historyMode === "local" ? "total_tokens" : cloudMetric
  property string historyGrain: "day"
  readonly property var observedHistory: calendar.cloudObservedHistory
  readonly property var historyView: calendar.view
  readonly property string historyStatus: {
    var local = historyMode === "local"
    var scope = local ? "Local router · Total tokens only"
      : historyMode === "combined" && historyMetric === "total_tokens" ? "Cloud + router" : "Cloud"
    if (observedHistory.state === "loading") return "History loading"
    var state = ({observed:"Dated sampled totals", zero:"Measured zero", baseline:"Undated baseline"})[historyView.state]
    var status = (state || "History unavailable") + " · " + scope
    if (local) return status
    if (calendar.staleSample) return status + " · stale cloud sample"
    if (observedHistory.state === "unavailable") return status + " · no cloud history"
    if (observedHistory.state === "malformed") return status + " · invalid cloud history"
    return status
  }
  // Prime the local view once, without opening the panel or refreshing
  // accounts. The first click normally needs no more work than a reopen.
  property bool historyPriming: false
  property bool historyReady: false
  function primeHistory() {
    if (!opened && !calendar.canReuse(Date.now())) historyPriming = true
  }
  function finishHistory() {
    historyReady = opened
    historyPriming = false
  }
  // A stalled file or clock must not leave a watcher running or block access
  // to the other controls. This is a deadline, not a delay on a ready chart.
  Timer {
    running: root.historyPriming || (root.opened && !root.historyReady)
    interval: root.opened ? 1800 : 10000
    onTriggered: root.finishHistory()
  }
  ObservedCalendar {
    id: calendar
    active: (root.showTokensToday && !button.vertical) || root.historyPriming || (root.opened && root.addStage === "")
    Component.onCompleted: Qt.callLater(root.primeHistory)
    onUsageDayChanged: Qt.callLater(root.primeHistory)
    onPrepared: root.finishHistory()
    historyPath: (Quickshell.env("XDG_STATE_HOME") || usage.home + "/.local/state")
      + "/omarchy/hermes-token-accounting/successor/history.json"
    usageDay: usage.usageDay
    mode: root.historyMode
    metric: root.historyMetric
    grain: root.historyGrain
    router: usage.routerSample
  }

  function recordedCount(n) { return usage.tokenCount(n) ? usage.formatTokenCount(n) : "—" }
  function providerTokens(provider) {
    if (!provider || provider.readOnly || provider.account || provider.localModel || provider.providerId === "local") return ""
    // Do not attribute provider-wide counters to an account or a quota slot.
    // Repeater delegates can convert recentDays into a QML list. Read the
    // original native dated rows instead of that display copy.
    var owners = usage.enabledProviders.filter(p => p.providerId === provider.providerId && !p.readOnly)
    if (owners.length !== 1) return ""
    var totals = usage.tokenSummary(owners)
    if (totals.today === null && totals.recorded === null && totals.week === null) return ""
    var days = Object.keys(totals.byDay)
    var recent = days.reduce((sum, key) => sum + totals.byDay[key], 0)
    return recordedCount(totals.today) + " today · "
      + (days.length && usage.tokenCount(recent) ? recordedCount(recent) + " last 7 days · " : "")
      + recordedCount(totals.recorded) + " recorded"
  }
  function routerToday(sample, day) {
    if (!sample || sample.id !== "local" || sample.readOnly !== true || sample.hasLocalStats !== true) return ""
    var days = sample.recentDays
    var last = Array.isArray(days) && days.length ? days[days.length - 1] : null
    if (!last || last.date !== day || last.recorded !== true || !usage.tokenCount(last.messageCount)) return "Today: not observed"
    var models = sample.todayTokensByModel || {}
    var names = Object.keys(models).filter(id => usage.tokenCount(models[id]) && models[id] > 0)
    names.sort((a, b) => models[b] - models[a] || a.localeCompare(b))
    if (!names.length || names.reduce((sum, id) => sum + models[id], 0) !== last.messageCount)
      return "Today: " + recordedCount(last.messageCount)
    return "Today: " + names.map(id => id + " " + recordedCount(models[id])).join(" · ")
  }
  function routerDetail(sample, day) {
    var today = routerToday(sample, day)
    if (!today || !sample.modelUsage) return today
    // Same engine counters as the week and the chart. Display only.
    var recorded = usage.tokenSummary([{modelUsage: sample.modelUsage}]).recorded
    return recorded === null ? today : today + "\\nRouter history: " + recordedCount(recorded) + " recorded"
  }

'''

ROUTER_TODAY = '''          Text {
            objectName: "routerToday"
            visible: root.indexShown && !!usage.routerStats && text !== ""
            width: column.width
            text: root.routerDetail(usage.routerSample, usage.usageDay)
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
          }

'''


def studio_actions(text):
    # Current omarchy-studio implements only theme and game. The other two
    # use omarchy-agent's prompt interface, including on a specific account.
    marker = '    { glyph: "󰊴", label: Commons.I18n.t("agents.game"), kind: "game" }'
    text = change(text, marker, '''    { glyph: "󰐱", label: "Plugin", kind: "plugin" },
    { glyph: "󰣆", label: "App", kind: "app" },
''' + marker)
    marker = '  function startPrompt(kind) {'
    text = change(text, marker, '''  function starterCommand(kind, target) {
    if (kind === "theme" || kind === "game") return ["omarchy-studio"].concat(target, ["--new", kind])
    var command = ["omarchy-agent"].concat(target, ["--pick"])
    if (kind === "plugin") {
      var config = Quickshell.env("XDG_CONFIG_HOME") || usage.home + "/.config"
      return command.concat(["--dir", config + "/omarchy/plugins", "--prompt",
        "Make me a new Omarchy shell plugin. Ask me what I'd like it to do, then build it following the omarchy-make-plugin skill and enable it."])
    }
    if (kind === "app") return command.concat(["--prompt",
      "Make me a new app for my Omarchy desktop. Ask me what it should do, then build it following the omarchy-make-app skill and install it so it shows up in the app launcher."])
    return []
  }

''' + marker)
    text = change(text, '    Util.execArgv(["omarchy-studio", "--new", kind])',
                  '    Util.execArgv(starterCommand(kind, []))')
    return change(text, '    if (kind) command.push("--new", kind)',
                  '    if (kind) command = starterCommand(kind, command.slice(1))')


def history_panel():
    chart = change(managed.HISTORY_PANEL, '            id: observedHistorySection',
                   '            id: observedHistorySection\n            visible: root.indexShown')
    # Use the same wrapping, keyboard-accessible control as the grain picker.
    flow = '            Flow {\n'
    metrics = chart.index(flow)
    grain = chart.index(flow, metrics + len(flow))
    end = chart.index('            Text {\n', grain)
    picker = chart[grain:end].replace('historyGrain', 'historyMode')
    start = picker.index('                model: [')
    buttons = picker.index('                Ui.Button {', start)
    picker = change(picker, picker[start:buttons], '''                model: [{id:"local", label:"Local"}, {id:"cloud", label:"Cloud"}, {id:"combined", label:"All"}]
''')
    # Router dates contain total tokens only. Preserve the cloud metric so
    # switching back restores the previous selection without changing grain.
    chart = chart[:metrics] + picker + flow + '              visible: root.historyMode !== "local"\n' + chart[metrics + len(flow):]
    chart = change(chart, 'onClicked: root.historyMetric = modelData.id', 'onClicked: root.cloudMetric = modelData.id')
    start = chart.index('              text: ({observed:')
    end = chart.index('              color: root.dim', start)
    chart = change(chart, chart[start:end], '              text: root.historyStatus\n')
    start = chart.index('              text: root.historyMode === "combined"')
    end = chart.index('              color: root.dim', start)
    chart = change(chart, chart[start:end], '''              text: (root.historyView.selectionError ? "Calendar unavailable" : "Current calendar")
                + (calendar.displayClock ? " · " + calendar.displayClock.timezone : "")
''')
    chart = change(chart, '"unknown" : modelData.value)', '"unknown" : root.recordedCount(modelData.value))')
    return change(chart, '(modelData.partial ? "+" : "")', '(modelData.value !== null && modelData.partial ? "+" : "")')


def panel(text):
    text = studio_actions(text)
    text = change(text, 'readonly property bool blankSlate: usage.enabledProviders.length === 0',
                  'readonly property bool blankSlate: !observedHistory.data && usage.enabledProviders.length === 0')
    text = change(text, 'import qs.Ui\n', 'import qs.Ui\nimport qs.Ui as Ui\n')
    marker = '  moduleName: "omarchy.agents"\n'
    helpers = managed.HISTORY_PANEL_FUNCTIONS
    text = change(text, marker, marker + BINDINGS + helpers[helpers.index('  function historySourceColor'):])
    text = change(text, '    openRefresh.stop()', '    historyReady = false\n    openRefresh.stop()')
    text = change(text, '    usage.refreshUsageDay()', '''    usage.refreshUsageDay()
    historyReady = addStage !== "" || calendar.canReuse(Date.now())
    historyPriming = false''')
    # Keep the two read-only file watches together. This does not open the
    # panel or run its external provider/limits refresh.
    text = change(text, '    panelVisible: panel.visible', '    panelVisible: calendar.active || root.opened || panel.visible')
    text = change(text, '''    labelText: root.showTokensToday && !vertical && usage.tokenTotals.today !== null
      ? usage.formatTokenCount(usage.tokenTotals.today) : ""''', '''    labelText: root.showTokensToday && !vertical && calendar.allToday && calendar.allToday.value !== null
      ? usage.formatTokenCount(calendar.allToday.value) + (calendar.allToday.partial ? "+" : "") : ""''')
    text = change(text, '    open: root.opened\n', '    open: root.opened && root.historyReady\n')
    # Keep the native title, activity and actions pinned above the scroller.
    start = text.index('          // ---------- Hero:')
    end = text.index('          TokenTotals {\n', start)
    hero = text[start:end]
    text = change(text, hero, '')
    for button in ('instructionsButton', 'addButton'):
        hero = change(hero, f'if (hasCursor) root.revealItem({button})',
                      'if (hasCursor && !root.pointerActive) panelFlick.contentY = 0')
    pinned = '''      Column {
        id: pinnedHeader
        width: parent.width
        spacing: column.spacing

''' + indent(dedent(hero).rstrip(), '        ') + '\n      }\n\n'
    text = change(text, 'panel.fittedContentHeight(panel.loadedContentHeight, Style.space(860))',
                  'panel.fittedContentHeight(panel.loadedContentHeight)')
    text = change(text, '      implicitHeight: column.implicitHeight\n', '''      readonly property real headerSpace: pinnedHeader.implicitHeight + column.spacing
      implicitHeight: column.implicitHeight + headerSpace
''')
    marker = '      Flickable {\n        id: panelFlick'
    text = change(text, marker, pinned + marker)
    text = change(text, '        anchors.fill: parent\n        anchors.leftMargin: -overhang',
                  '        anchors.fill: parent\n        anchors.topMargin: keyCatcher.headerSpace\n        anchors.leftMargin: -overhang')
    start = text.index('          TokenTotals {\n')
    end = text.index('          Loader {\n            id: addViewLoader', start)
    text = change(text, text[start:end], history_panel())
    # The observer is a standalone section, not the last provider's footer.
    start = text.index('          PanelSeparator {\n            visible: root.indexShown && !!usage.routerStats')
    end = text.index('          // ---------- Vibe Studios', start)
    router = text[start:end]
    text = change(text, router, '')
    marker = '          LocalStatistics {\n'
    router = change(router, marker, ROUTER_TODAY + marker)
    marker = '          Repeater {\n            id: providerSections'
    text = change(text, marker, router + marker)
    footer = change(managed.TOKEN_PROVIDER_TEXT, '    Text {', '    Text {\n      objectName: "providerTokenCounts"')
    footer = change(footer, 'section.provider ? String(root.recordedTotals.byProvider[section.provider.providerId] || "") : ""',
                    'root.providerTokens(section.provider)')
    marker = "  }\n\n  // A provider's mark, falling back"
    return change(text, marker, '\n' + footer + marker)
