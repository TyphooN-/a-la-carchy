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

CODEX_CARDS = '''  // Only the local collector publishes the workspace + subject digest.
  // A plan, email, position or quota clock is never an identity.
  function codexSeat(principal) {
    if (typeof principal !== "string" || !/^[a-f0-9]{64}$/.test(principal)) return ""
    var id = "codex-hermes-" + principal
    var entry = hermesEntry(id)
    return entry && entry.provider === "openai-codex" && entry.principalId === principal ? id : ""
  }

  function codexTier(plan, principal, hermes) {
    var raw = typeof plan === "string" ? plan : ""
    var key = raw.toLowerCase().replace(/ /g, "_")
    // Saved annotations refine generic Business only. An explicit plan from
    // the subscription wins, including when a member has changed tiers.
    if (key === "team" || key === "business" || key === "self_serve_business_usage_based" || (hermes && key === "hermes")) {
      var id = codexSeat(principal)
      var labels = setting("hermesPlanLabels", ({}))
      var label = id && labels && typeof labels === "object" && !Array.isArray(labels)
        && Object.prototype.hasOwnProperty.call(labels, id) ? labels[id] : ""
      if (label === "Business Standard" || label === "Business Premium") return label
      return hermes ? raw : "Business"
    }
    // Registered account plans can be raw wire names; RPC labels already
    // carry their display names. Do not turn generic Pro into a price tier.
    var plans = {business_standard:"Business Standard", business_premium:"Business Premium",
      self_serve_business_prolite:"Business Premium",
      free:"Free", go:"Go", plus:"Plus", pro:"Pro", prolite:"Pro 100", promax:"Pro 500",
      edu:"Edu", edu_plus:"Edu Plus", edu_pro:"Edu Pro", enterprise:"Enterprise",
      enterprise_cbp_automation:"Enterprise (Automation)", enterprise_cbp_usage_based:"Enterprise", ent26:"Enterprise"}
    return Object.prototype.hasOwnProperty.call(plans, key) ? plans[key] : raw
  }

  function mirrorsQuota(cli, p) {
    return p.readOnly === true && p.credentialProvider === "openai-codex"
      && typeof cli.principalId === "string" && /^[a-f0-9]{64}$/.test(cli.principalId)
      && p.providerId === "codex-hermes-" + cli.principalId
  }

  function subscriptionCards(list) {
    // Filter only the display copy. Keep the native subscription owner in
    // subscribedProviders for history, launch targets and synchronization.
    var owners = list.filter(function(p) { return p.providerId === "codex" && !p.readOnly })
    if (owners.length !== 1) return list
    var cli = owners[0], accounts = cli.accounts || []
    var identities = accounts.length ? accounts : [cli]
    var hidden = []
    for (var i = 0; i < identities.length; i++) {
      var candidate = identities[i]
      if (!candidate) continue
      var matches = list.filter(function(p) { return mirrorsQuota(candidate, p) })
      if (matches.length !== 1) continue
      var seat = matches[0]
      if (identities.filter(function(a) { return a && mirrorsQuota(a, seat) }).length !== 1) continue
      // Keep native account actions, additional windows, credits and errors.
      // A plain mirror uses the numbered card and the native summary footer.
      var nativeNeeded = accounts.length || cli.balance || cli.spend || cli.resetCredits
        || cli.usageStatusText || cli.authHelpText || !hermesQuotaFresh(seat)
        || (cli.tierLabel && cli.tierLabel !== seat.tierLabel)
        || (cli.limits || []).length > seat.limits.length
        || (cli.limits || []).some(function(w) {
          if (!w || w.title) return true
          var label = w.label === "5h window" ? "5-hour window" : w.label === "Weekly (7-day)" ? "7-day window" : w.label
          return !seat.limits.some(function(other) { return other && other.label === label })
        })
      hidden.push(nativeNeeded ? seat : cli)
    }
    return list.filter(function(p) { return hidden.indexOf(p) < 0 })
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


def codex_lines(text, change):
    # The active provider's identity must not bleed into its other logins.
    text = change(text, '      tierLabel: displayTier(record),', '''      principalId: record.id === "codex" && codexSeat(record.principalId) ? record.principalId : "",
      tierLabel: record.id === "codex" ? codexTier(record.tierLabel, record.principalId, false) : displayTier(record),''')
    return change(text, '          tierLabel: String(a.plan || ""),', '''          principalId: p.providerId === "codex" && codexSeat(a.principalId) ? a.principalId : "",
          tierLabel: p.providerId === "codex" ? codexTier(a.plan, a.principalId, false) : String(a.plan || ""),''')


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
    main = codex_lines(main, managed.replace_once)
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
