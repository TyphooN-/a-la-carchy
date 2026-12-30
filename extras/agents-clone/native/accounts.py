"""Stage the Codex display fix for an existing native Agents history clone.

Run accounts.py INPUT_UI_DIR NEW_OUTPUT_DIR before versioning the clone.
Only Main.qml and Panel.qml are emitted. Use both together; this does not
install a widget, read account records or run any collectors.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-router-stats'))
import stage_plugin as managed


def inventory():
    contract = managed.credential_contract()
    source = managed.HERMES_INVENTORY_MAIN
    # Never transport even an empty account identifier to another device.
    start = source.index('  function hermesSyncedRecord(')
    end = source.index('  function hermesCleanRecord(')
    source = source[:start] + source[end:]
    source = source.replace('__HERMES_PROVIDER_LABELS__', json.dumps(contract['PROVIDER_LABELS']))
    source = source.replace('__HERMES_REASONS__', json.dumps(contract['REASONS']))
    fresh = managed.HERMES_QUOTA_FUNCTIONS.split('  function hermesQuotaText(')[0]
    return source + fresh.replace('root.nowMs', 'quotaNowMs').replace('usage.setting(', 'setting(')


CARDS = '''  property double quotaNowMs: Date.now()

  // Number by the verified inventory, never by load order, quota or drag rank.
  function accountHeading(id) {
    var provider = hermesInventoryIndex[id].provider
    var ids = Object.keys(hermesInventoryIndex).filter(function(key) {
      return hermesInventoryIndex[key].provider === provider
    }).sort()
    var number = ids.indexOf(id) + 1
    if (provider === "gemini") return "Gemini" + (ids.length > 1 ? " " + number : "") + " (Hermes)"
    return "Codex " + number + " (Hermes)"
  }

'''

CODEX_CARDS = '''  // Compare two fresh displays, never account identities. Keep native actions,
  // balances and counters out of the read-only inventory.
  function mirrorsQuota(cli, p) {
    if (p.readOnly !== true || p.credentialProvider !== "openai-codex"
        || !/^codex-hermes-[a-f0-9]{64}$/.test(p.providerId) || !hermesQuotaFresh(p)
        || cli.readOnly || cli.accounts.length || cli.limits.length !== 2 || p.limits.length !== 2
        || cli.limitsStale || cli.usageStatusText || cli.authHelpText || cli.balance || cli.spend || cli.resetCredits) return false

    // The CLI calls Team plans Business. A generic label can match a
    // configured subtype, but two different explicit plans never match.
    var plan = String(cli.tierLabel || "").toLowerCase()
    var seat = String(p.tierLabel || "").toLowerCase()
    if (/^(team|business)$/.test(plan)) {
      if (!/^(team|business( standard| premium)?)$/.test(seat)) return false
    } else if (!plan || plan !== seat) return false

    var skew = 15000  // independent request latency and whole-second clocks
    var interval = Number(setting("refreshIntervalSec", 900))
    if (!isFinite(interval) || interval < 30 || interval > 3600) interval = 900
    function sample(row) {
      var result = { fetched: row.limitsFetchedAt }
      if (!Number.isFinite(result.fetched) || result.fetched <= 0 || result.fetched > quotaNowMs + skew
          || quotaNowMs - result.fetched > Math.max(60, interval) * 2000) return null
      for (var i = 0; i < 2; i++) {
        var item = row.limits[i]
        if (!item || !Number.isFinite(item.percent) || item.percent < 0 || item.percent > 1) return null
        var reset = Date.parse(item.resetsAt)
        if (!Number.isFinite(reset) || reset <= quotaNowMs) return null
        var key = String(item.label || "").toLowerCase()
        if (/^(5h|5-hour) window$/.test(key)) {
          result.start = reset - 5 * 3600000
          result.unused = item.percent === 0
        } else if (/^(weekly \\(7-day\\)|7-day window)$/.test(key)) {
          result.week = reset
          result.used = item.percent
        }
      }
      return result.week && Number.isFinite(result.start) ? result : null
    }
    var a = sample(cli), b = sample(p)
    if (!a || !b) return false
    // The generic Business summary can also advertise two empty windows
    // starting at the poll itself. Neither is an independent running clock.
    // Keep its usage and launch targets in the footer, never on a seat.
    if (a.unused && a.used === 0 && Math.abs(a.start - a.fetched) <= skew
        && Math.abs(a.week - 7 * 86400000 - a.fetched) <= skew)
      return /^(team|business)$/i.test(cli.tierLabel) && /^Business (Standard|Premium)$/.test(p.tierLabel)
    if (Math.abs(a.week - b.week) > 1000) return false
    if (Math.abs(a.start - b.start) <= 1000) return true

    // Until first use, Codex reports a full five hours from each poll. A
    // later poll can see the first request instead. Never widen the weekly
    // match or treat two different active sessions as a single window.
    var older = a.fetched < b.fetched ? a : b
    var newer = older === a ? b : a
    if (!older.unused || Math.abs(older.start - older.fetched) > skew || older.used <= 0
        || newer.used < older.used || Math.round(newer.used * 100) - Math.round(older.used * 100) > 1) return false
    if (newer.unused) return newer.used === older.used && Math.abs(newer.start - newer.fetched) <= skew
    return newer.start >= older.fetched - skew && newer.start <= newer.fetched + skew
  }

  function subscriptionCards(list) {
    return list.filter(function(p) {
      return p.providerId !== "codex" || list.filter(function(other) { return mirrorsQuota(p, other) }).length !== 1
    })
  }

'''
CARDS += CODEX_CARDS


CODEX_TOTAL = '''  // A provider-wide footer, not a charge to whichever seat is last.
  function codexSummaryOwner(index) {
    var lines = root.providers
    if (!lines[index] || lines[index].credentialProvider !== "openai-codex") return null
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].providerId === "codex" || (i > index && lines[i].credentialProvider === "openai-codex")) return null
    }
    return usage.subscribedProviders.find(function(p) { return p.providerId === "codex" }) || null
  }

  function codexProviderTotal(index) {
    var owner = codexSummaryOwner(index)
    if (!owner) return ""
    var counts = root.providerTokens(owner)
    return counts ? "Codex total · " + counts : "Codex CLI"
  }

'''


def panel(text, change):
    # Keep keyboard and mouse actions away from the read-only identities.
    for signature, guard in (
        ('signOutArgs(line)', 'if (line && line.readOnly) return []'),
        ('removable(line)', 'if (line && line.readOnly) return false'),
        ('renameAccount(p, account, label)', 'if (p && p.readOnly) return'),
        ('useAccount(p, account)', 'if (p && p.readOnly) return'),
        ('supportsSignIn(p)', 'if (p && p.readOnly) return false'),
        ('desktopFor(provider)', 'if (provider && provider.readOnly) return null'),
        ('launches(provider)', 'if (provider && provider.readOnly) return false'),
        ('defaultIdFor(provider)', 'if (provider && provider.readOnly) return ""'),
    ):
        before = '  function ' + signature + ' {\n'
        text = change(text, before, before + '    ' + guard + '\n')
    text = change(text, '    deleteTarget = null\n    if (!target) return',
                  '    deleteTarget = null\n    if (!removable(target)) return')
    text = change(text, '    id: usage\n    settings: root.settings',
                  '    id: usage\n    quotaNowMs: root.nowMs\n    settings: root.settings')
    text = change(text, '  function limitWindows(p) {\n    if (!p) return []',
                  '  // Filter stale Hermes windows here; keep percentages in the shared CompactLimit tooltip.\n'
                  '  function limitWindows(p) {\n    if (!p || !usage.hermesQuotaFresh(p)) return []')
    text = codex_panel(text, change, "  }\n\n  // A provider's mark, falling back")
    text = change(text, '  function usageNote(item) {', '''  function usageNote(item) {
    if (item && item.credentialProvider === "openai-codex" && !usage.hermesQuotaFresh(item) && !item.usageStatusText)
      return "Quota stale"''')
    return router_heading(text, change)


def codex_panel(text, change, footer):
    # Keep keyboard and mouse routed to the original native provider. The
    # surrounding read-only accounts never become CLI or desktop targets.
    text = change(text, '        rows.push(line)', '''        rows.push(line)
        var owner = codexSummaryOwner(p)
        if (owner) {
          var buttons = []
          if (launches(owner)) buttons.push({ kind: "codexLaunch", index: p })
          if (desktopFor(owner)) buttons.push({ kind: "codexDesktop", index: p })
          if (buttons.length) rows.push(buttons)
        }''')
    marker = '    else if (target.kind === "providerLaunch")'
    text = change(text, marker, '''    else if (target.kind === "codexLaunch") runLine(codexSummaryOwner(target.index))
    else if (target.kind === "codexDesktop") launchDesktop(codexSummaryOwner(target.index))
''' + marker)
    text = change(text, 'if (["provider", "providerSignin", "providerLaunch",',
                  'if (["codexLaunch", "codexDesktop", "provider", "providerSignin", "providerLaunch",')
    marker = '  function usageNote(item) {'
    text = change(text, marker, CODEX_TOTAL + marker)
    return change(text, footer, '''
    Row {
      id: summary
      objectName: "codexSummary"
      readonly property var owner: root.codexSummaryOwner(section.providerIndex)
      visible: !!owner
      width: parent.width
      spacing: Style.space(6)
      Text {
        width: Math.max(0, summary.width - buttons.width - summary.spacing)
        textFormat: Text.PlainText
        text: root.codexProviderTotal(section.providerIndex)
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }
      Row {
        id: buttons
        spacing: summary.spacing
        PanelActionButton {
          visible: !!summary.owner && root.launches(summary.owner)
          outlined: true
          iconText: "󰞷"
          tooltipText: Commons.I18n.t("agents.launchHarness").arg("Codex")
          foreground: root.foreground
          fontFamily: root.fontFamily
          hasCursor: root.hasKey("codexLaunch", section.providerIndex)
          onHovered: on => { if (on) root.hoverAt("codexLaunch", section.providerIndex) }
          onClicked: root.runLine(summary.owner)
        }
        PanelActionButton {
          readonly property var app: root.desktopFor(summary.owner)
          visible: !!app
          outlined: true
          iconText: "󰍹"
          tooltipText: app ? Commons.I18n.t("agents.openDesktopApp").arg(app.name) : ""
          foreground: root.foreground
          fontFamily: root.fontFamily
          hasCursor: root.hasKey("codexDesktop", section.providerIndex)
          onHovered: on => { if (on) root.hoverAt("codexDesktop", section.providerIndex) }
          onClicked: root.launchDesktop(summary.owner)
        }
      }
    }
''' + footer)


def router_heading(text, change):
    # The observer is a sibling of all subscriptions, never a provider's note.
    marker = '          LocalStatistics {\n'
    return change(text, marker, '''          PanelSeparator {
            visible: root.indexShown && !!usage.routerStats
            foreground: root.foreground
          }

          Text {
            objectName: "routerHeading"
            visible: root.indexShown && !!usage.routerStats
            width: column.width
            text: Commons.I18n.t("agents.router.title")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            font.bold: true
          }

''' + marker)


def router(text, change):
    from router_panel import render
    return render(text, separate_heading=True)


def stage_cards(source, target):
    main = (source / 'Main.qml').read_text()
    view = (source / 'Panel.qml').read_text()
    start = main.index('  // Suppress only a redundant view of BOTH reset clocks.')
    end = main.index('  // Subscription slots, legacy roll-ups', start)
    old = main[start:end]
    # Bind just the replaced functions; unrelated provider and history code
    # varies between builds and must survive the transformation untouched.
    if (hashlib.sha256(old.encode()).hexdigest() != '2e91d19393684d0747e357b635c6cca64bebb765493cece63ccefc1b1dab742c'
            or main.count('accountLines(subscriptionCards(subscribedProviders))') != 1
            or 'codexSummaryOwner' in view or 'function providerTokens(provider)' not in view):
        raise ValueError(managed.UNSUPPORTED)
    main = managed.replace_once(main, old, CODEX_CARDS)
    view = codex_panel(view, managed.replace_once, '\n    Text {\n      objectName: "providerTokenCounts"')
    target.mkdir(mode=0o700)
    for name, data in [('Main.qml', main), ('Panel.qml', view)]:
        with (target / name).open('x') as out:
            out.write(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    stage_cards(args.source, args.target)
