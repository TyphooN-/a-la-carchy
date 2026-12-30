#!/usr/bin/env python3
"""Adapt a native LocalStatistics.qml to also read the managed router observer."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-router-stats'))
from stage_plugin import LIVE_ENGINE_MEMORY, LIVE_VALIDATION, replace_once


# Emit the same locale-aware format for the bar, calendar and router. Promote
# a rounded 1000.0 to the next unit, without rounding any accounting inputs.
TOKEN_FORMAT = '''  function formatTokenCount(n) {
    if (!Number.isSafeInteger(n) || n < 0) return "—"
    if (n < 1000) return I18n.formatNumber(n)
    var unit = 0, divisor = 1000
    while (unit < 3 && n >= 999.95 * divisor) {
      unit++
      divisor *= 1000
    }
    return I18n.formatNumber(Math.round(n / (divisor / 10)) / 10, 1) + "KMBT"[unit]
  }'''


MANAGED = '''  function routerCount(value) {
    return numeric(value) && Number.isInteger(value) ? valueText(value) : "—"
  }

  function routerRates(lines, row, live, metrics) {
    var tasks = [], averages = [], measured = false
    for (var phase of ["generation", "prompt"]) {
      var label = phase === "generation" ? Commons.I18n.t("agents.router.generation") : Commons.I18n.t("agents.router.prompt")
      var task = localLiveRateValue(row, phase, live)
      var rate = task !== null ? task : metrics && localEngineRateValue(row, metrics, phase)
      if (!numeric(rate) || rate <= 0) {
        if (metrics) averages.push(label.arg("—"))
        continue
      }
      var rounded = Number(rate.toFixed(2))
      var text = label.arg(valueText(rounded || rate))
      if (task === null) {
        averages.push(text)
        measured = true
        continue
      }
      // A retained prompt rate may predate the latest generation sample.
      var span = row[phase + "WindowSec"]
      if (!tasks.length || tasks[0].span !== span) tasks.push({span: span, labels: []})
      tasks[tasks.length - 1].labels.push(text)
    }
    for (var group of tasks) {
      lines.push(group.labels.join(" · "))
      lines.push(Commons.I18n.t("agents.router.sampled").arg(valueText(group.span)))
    }
    if (measured) lines.push(Commons.I18n.t("agents.router.averages"))
    if (averages.length) lines.push(averages.join(" · "))
  }

  function managedRouterLines(live) {
    var ttl = live.staleAfterSec
    var models = Array.isArray(live.models) && localLiveModels(live)
    if (!models || !localLiveFresh(live.observedAt, ttl)) return [Commons.I18n.t("agents.router.stale")]
    if (!models.length) return [activityText(typeof live.status === "string" && live.status.length <= 512 ? live.status : null)]

    // The observer's status and top-level activity describe admitted slots
    // only. A separate, worker-bound scrape can still measure zero or more
    // active requests. Count processing workers, not requests or aliases.
    var lines = [], processing = 0, unknown = false
    for (var row of models) {
      if (row.state === "shared worker (counted once)") continue
      var metrics = localLiveMetrics(row, live)
      var slots = row.slotsState === "available" && localLiveFresh(row.observedAt, ttl)
        && row.observedAt <= live.observedAt && Number.isInteger(row.slotCount)
        && row.slotCount > 0 && row.slotCount <= 256 && Number.isInteger(row.activeRequests)
        && row.activeRequests >= 0 && row.activeRequests <= row.slotCount
        && row.state === (row.activeRequests ? "processing" : "idle")
      var active = slots ? row.activeRequests : metrics && metrics.activeRequests
      if (active === null) unknown = true
      else if (active > 0) processing++
      lines.push(row.model + " · " + stateText(active === null ? null : active ? "processing" : "idle"))
      if (active !== null || (metrics && numeric(metrics.queuedRequests)))
        lines.push(Commons.I18n.t("agents.router.requests").arg(routerCount(active))
          .arg(routerCount(metrics && metrics.queuedRequests)).arg(routerCount(slots ? row.slotCount : null)))
      routerRates(lines, row, live, metrics)
      if (slots && (numeric(row.contextUsed) || numeric(row.contextCapacity) || numeric(row.promptCacheTokens)))
        lines.push(Commons.I18n.t("agents.router.context").arg(formatTokenCount(row.contextUsed))
          .arg(formatTokenCount(row.contextCapacity)).arg(formatTokenCount(row.promptCacheTokens)))
      if (metrics) {
        var ratio = metrics.kvCacheUsageRatio
        var percent = numeric(ratio) && ratio <= 1 ? Commons.I18n.formatNumber(ratio * 100, 1) + "%" : ""
        var tokens = formatTokenCount(metrics.kvCacheTokens)
        if (tokens !== "—" || percent)
          lines.push(Commons.I18n.t("agents.router.occupancy").arg(tokens === "—" ? percent : tokens + (percent ? " · " + percent : "")))
      }
    }
    if (!unknown && lines.length)
      lines.unshift(Commons.I18n.tn("agents.router.loaded", models.length).arg(valueText(models.length)).arg(valueText(processing)))
    return lines.length ? lines : [Commons.I18n.t("agents.router.unknown")]
  }

'''


def render(text, *, separate_heading=False):
    """Keep the native formatter for stock observations and the shared week footer."""
    if separate_heading:
        text = replace_once(text, 'var lines = [Commons.I18n.t("agents.router.title")]', 'var lines = []')
    for field in ('week.totalTokens', 'week.inputTokens', 'week.outputTokens', 'model.contextUsed',
                  'model.contextCapacity', 'model.promptCacheTokens', 'model.kvCacheTokens'):
        text = replace_once(text, f'valueText({field})', f'formatTokenCount({field})')
    # Managed weeks do not include native sample counters or a last-sample time.
    text = replace_once(text, '        + " · " + Commons.I18n.tn("agents.router.samples", week.samples).arg(valueText(week.samples)))',
                        '        + (numeric(week.samples) ? " · " + Commons.I18n.tn("agents.router.samples", week.samples).arg(valueText(week.samples)) : ""))')
    text = replace_once(text, '      lines.push(Commons.I18n.t("agents.router.lastSample")',
                        '      if (numeric(week.lastSampleAt)) lines.push(Commons.I18n.t("agents.router.lastSample")')
    text = replace_once(text, '  onProviderChanged: if (provider) nowMs = Date.now()', '''  property var localRecentEngineRates: ({})
  onProviderChanged: {
    nowMs = Date.now()
    localRecentEngineRates = localRememberEngineRates(provider)
  }''')
    anchor = '  function formatStatus() {'
    checks = ''.join(replace_once(part, 'root.localRateNowMs', 'root.nowMs')
                     for part in (LIVE_VALIDATION, LIVE_ENGINE_MEMORY))
    formatter = TOKEN_FORMAT.replace('I18n.', 'Commons.I18n.')
    text = replace_once(text, anchor, formatter + '\n\n' + checks + MANAGED + anchor)
    return replace_once(text, '    } else {\n      lines.push(activityText(live.status))', '''    } else if (live.contract === "local-task-rates/1") {
      lines = lines.concat(managedRouterLines(live))
    } else {
      lines.push(activityText(live.status))''')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path, help='new file in a staging directory')
    parser.add_argument('--separate-heading', action='store_true')
    args = parser.parse_args()
    result = render(args.source.read_text(), separate_heading=args.separate_heading)
    with args.target.open('x') as output:
        output.write(result)
