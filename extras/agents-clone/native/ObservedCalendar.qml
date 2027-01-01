import QtQuick
import QtQml.WorkerScript
import Quickshell.Io
import "History.js" as History

// The selected feed is a read-only view, never a native provider or sync input.
Item {
  id: root
  visible: false
  required property bool active
  required property string historyPath
  required property string usageDay
  required property string metric
  required property string grain
  required property string mode
  required property var router
  readonly property string days: router && router.id === "local" && router.readOnly === true && router.hasLocalStats === true
    ? JSON.stringify({id: "local", readOnly: true, hasLocalStats: true, recentDays: router.recentDays}) : ""
  property int revision: 0
  property int selection: 0
  property bool loading: false
  property var cloudObservedHistory: ({state: "loading", data: null})
  readonly property var emptyView: History.selectDatedHistory(null, null, null, {}, Date.now())
  property var view: emptyView
  property var allToday: null
  property var displayClock: null
  readonly property bool staleSample: !!view.staleCloudObservedAt || (view.coverage.cloudKnown
    && !!cloudObservedHistory.data && calendarNowMs - Date.parse(cloudObservedHistory.data.observedAt) > History.cloudHistoryMaxAgeMs)
  signal prepared()

  // CLOCK_HELPER

  // Keep only the painted aggregates and their date context between opens.
  // A same-day snapshot can stay on screen during renewal, but its old clock
  // is never passed to the worker. Only the shell knows the local date.
  function canReuse(now) {
    if (!displayClock || view.selectionError || view.metric !== metric || view.grain !== grain || view.mode !== mode
        || now < Date.parse(displayClock.observedAt)) return false
    return displayClock.localCalendarAligned ? displayClock.keys.day === usageDay
                                             : now < Date.parse(displayClock.expiresAt)
  }
  function clearView() {
    displayClock = null
    view = emptyView
  }
  function acceptClock(payload) {
    calendarClock = payload
    if (!payload) {
      allToday = null
      clearView()
      prepared()
    }
  }

  // Renew the lease while either the chart or the daily bar is visible.
  // WallClock advances usageDay separately; this never polls a collector.
  Timer {
    id: expiry
    onTriggered: {
      if (!root.calendarClock || !root.calendarClock.localCalendarAligned) root.allToday = null
      root.calendarClock = null
      root.refreshCalendarClock()
    }
  }
  onCalendarClockChanged: {
    expiry.stop()
    if (active && calendarClock) {
      expiry.interval = Math.max(1, Date.parse(calendarClock.expiresAt) - Date.now())
      expiry.start()
    }
    requestView()
  }
  onUsageDayChanged: {
    calendarGeneration++
    allToday = null
    clearView()
    calendarClock = null
    if (active && !loading) refreshCalendarClock()
  }
  onHistoryPathChanged: {
    revision++
    allToday = null
    clearView()
    cloudObservedHistory = {state: "loading", data: null}
  }
  onActiveChanged: {
    calendarGeneration++
    calendarClock = null
    loading = active
    if (!active) {
      revision++
      allToday = null
      worker.sendMessage({type: "clear"})
    } else {
      calendarNowMs = Date.now()
      if (!canReuse(calendarNowMs)) clearView()
    }
  }
  onDaysChanged: if (active) requestView()
  onMetricChanged: requestView()
  onGrainChanged: requestView()
  onModeChanged: requestView()

  function load(content) {
    revision++
    loading = true
    // Never keep a lost cloud contribution, but don't blink a router-only
    // chart just because the cloud file is still missing.
    if (!content && cloudObservedHistory.data) {
      allToday = null
      if (mode !== "local") clearView()
    }
    worker.sendMessage({type: "load", revision: revision, text: content})
  }
  function requestView() {
    selection++
    if (!active) return
    if (!canReuse(Date.now())) clearView()
    if (calendarClock) Qt.callLater(sendSelection)
  }
  function sendSelection() {
    if (!active || !calendarClock || loading || cloudObservedHistory.state === "loading") return
    worker.sendMessage({type: "view", revision: revision, selection: selection,
                        metric: metric, grain: grain, mode: mode, clock: calendarClock,
                        local: days ? JSON.parse(days) : null})
  }
  WorkerScript {
    id: worker
    source: "HistoryWorker.js"
    onMessage: message => {
      if (!root.active || message.revision !== root.revision) return
      if (message.type === "loaded") {
        root.loading = false
        root.calendarNowMs = Date.now()
        root.cloudObservedHistory = message.report
        if (!message.report.data && root.allToday && root.allToday.cloud.knownSources) root.allToday = null
        if (!message.report.data && root.view.coverage.cloudKnown) root.clearView()
        if (!root.calendarClock) root.refreshCalendarClock()
        root.requestView()
      } else if (message.type === "view" && message.selection === root.selection && root.calendarClock
                 && Date.now() < Date.parse(root.calendarClock.expiresAt)) {
        root.allToday = message.today && message.today.key === root.calendarClock.keys.day
          && (!root.calendarClock.localCalendarAligned || message.today.key === root.usageDay) ? message.today : null
        root.displayClock = message.view.selectionError ? null : root.calendarClock
        root.view = message.view
        root.prepared()
      }
    }
  }
  FileView {
    id: projection
    path: root.active ? root.historyPath : ""
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: if (root.active) root.load(projection.text())
    onLoadFailed: if (root.active) root.load("")
  }
}
