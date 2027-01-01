#!/usr/bin/python3
"""Stage a private native Agents build. Never change the Omarchy checkout or live settings."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ACCOUNTING = HERE.parents[1] / 'local-router-stats'
sys.path.insert(0, str(HERE))
import accounts
import calendar_panel


def replace_once(text, marker, replacement):
    if text.count(marker) != 1:
        raise ValueError(f'unsupported native source: {marker!r}')
    return text.replace(marker, replacement)


def native_hermes(source):
    # Interpose after native copy selection and full main/voice attribution,
    # before aggregating by model. The final session balance is not a detail.
    text = replace_once(source, '\tday, owner string\n',
                        '\tday, owner string\n\tfirstDay, lastDay string\n')
    text = replace_once(text, '\t\t\tp.usage = append(p.usage, c)',
                        '\t\t\tif c.day == "" {\n'
                        '\t\t\t\tc.firstDay, c.lastDay = hermesStampDay(first, now), hermesStampDay(last, now)\n'
                        '\t\t\t}\n\t\t\tp.usage = append(p.usage, c)')
    text = replace_once(text, '\tseenUsage := map[hermesUsageKey]bool{}',
                        '\tmeasured := observedReader()\n\tseenUsage := map[hermesUsageKey]bool{}')
    text = replace_once(text, '\t\t\tcharge(c)\n\t\t}\n\t\tfor k, row := range p.prompts {',
                        '\t\t\tchargeMeasured(c, path, measured, charge)\n\t\t}\n\t\tfor k, row := range p.prompts {')
    return replace_once(text, 'const hermesSessionKey = "id-routes-v2"',
                        'var hermesSessionKey = "id-routes-v2-measured-1:" + observedSeries')


def codex_overlay(module, scratch):
    # Reuse the file-store identity read already performed by the limits
    # cache. Never change the cache key, login selection, or the RPC itself.
    original = module / 'usage/agent_codex.go'
    text = replace_once(original.read_text(), 'func codexSignedInIdentity(home string, primary bool) string {', '''func codexSignedInIdentity(home string, primary bool) string {
	return codexLoginIdentity(home, primary, nil)
}

func codexLoginIdentity(home string, primary bool, principal *string) string {''')
    text = replace_once(text, '\tclaims := Obj(JWTClaims(tokens["id_token"])["https://api.openai.com/auth"])',
                        '\tjwt := JWTClaims(tokens["id_token"])\n\tclaims := Obj(jwt["https://api.openai.com/auth"])')
    marker = '\t\treturn workspace + "\\n" + user'
    text = replace_once(text, marker, '''		if principal != nil {
			*principal = codexDisplayPrincipal(tokens["account_id"], claims["chatgpt_account_id"], jwt["sub"])
		}
''' + marker)
    text = replace_once(text, 'func codexLimitsCache(home string, primary bool)',
                        'func codexLimitsCache(home string, primary bool, principal *string)')
    text = replace_once(text, 'id := codexSignedInIdentity(home, primary)', 'id := codexLoginIdentity(home, primary, principal)')
    text = replace_once(text, 'cache := codexLimitsCache(home, primary)',
                        'var beforePrincipal, afterPrincipal string\n\tcache := codexLimitsCache(home, primary, &beforePrincipal)')
    text = replace_once(text, '\t\treturn res\n\t}\n\trpc := fetchCodexRPC(home, primary)', '''		if beforePrincipal != "" {
			res["principalId"] = beforePrincipal
		}
		return res
	}
	rpc := fetchCodexRPC(home, primary)''')
    text = replace_once(text, 'after = codexLimitsCache(home, primary)', 'after = codexLimitsCache(home, primary, &afterPrincipal)')
    marker = 'sameLogin := cache != nil && after != nil && after.Path == cache.Path'
    text = replace_once(text, marker, marker + '''
	if sameLogin && beforePrincipal != "" && beforePrincipal == afterPrincipal {
		rpc["principalId"] = beforePrincipal
	}''')
    marker = 'extra := map[string]any{"resetCredits": rpc["resetCredits"]}'
    text = replace_once(text, marker, marker + '''
		if rpc["principalId"] != nil {
			extra["principalId"] = rpc["principalId"]
		}''')
    marker = 'accountName = Str(current["email"])'
    text = replace_once(text, marker, '''if current["principalId"] != nil {
			rpc["principalId"] = current["principalId"]
		}
		''' + marker)
    replacement = scratch / original.name
    replacement.write_text(text)
    helper = module / 'usage/codex_display.go'
    if helper.exists():
        raise ValueError('native codex_display.go already exists')
    return {str(original): str(replacement), str(helper): str(HERE / helper.name)}


def build_core(root, out, series, check=False):
    if not re.fullmatch('[0-9a-f]{64}', series):
        raise ValueError('supply the expected cloud series from the selected feed')
    module = root / 'cmd/omarchy-agents'
    original = module / 'usage/agent_hermes.go'
    extra = module / 'usage/observed.go'
    if extra.exists():
        raise ValueError('native observed.go already exists')
    env = dict(os.environ, GOPROXY='off', GOTOOLCHAIN='local', GOENV='off', GOWORK='off', CGO_ENABLED='0')
    with tempfile.TemporaryDirectory() as scratch:
        replacement = Path(scratch) / original.name
        replacement.write_text(native_hermes(original.read_text()))
        overlay = Path(scratch) / 'overlay.json'
        overlay.write_text(json.dumps({'Replace': {str(original): str(replacement), str(extra): str(HERE / 'observed.go'),
                                                   **codex_overlay(module, Path(scratch))}}))
        flags = ['-overlay', str(overlay), '-trimpath', '-buildvcs=false']
        if check:
            subprocess.run(['go', 'test', *flags, '-count=1', './...'], cwd=module, env=env, check=True)
        subprocess.run(['go', 'build', *flags, '-ldflags', '-X omarchy-agents/usage.observedSeries=' + series,
                        '-o', out / 'omarchy-agents-core', '.'], cwd=module, env=env, check=True)
    for src in (HERE / 'observed.py', ACCOUNTING / 'usage_history.py', ACCOUNTING / 'hermes_accounting.py'):
        shutil.copyfile(src, out / src.name)


PRESENTATION = '''  // Subscription slots, legacy roll-ups and live router observations are
  // not owners. Apply the same rule locally and on both sides of sync.
  function presentationOnly(id) {
    return hermesId(id) || id === "hermes-token-accounting" || id === "hermes-codex"
      || id === "local-router" || id === "local-transcripts"
  }

  function displayTier(record) {
    if (hermesId(record.id) && record.credentialProvider === "gemini") return "Google AI Studio API"
    if (hermesId(record.id) && record.credentialProvider === "openai-codex")
      return codexTier(record.tierLabel, record.principalId, true)
    return String(record.tierLabel || "")
  }

'''


def native_main(text, version):
    marker = '  function displayProvider(record, day) {\n'
    text = replace_once(text, marker, accounts.inventory() + accounts.CARDS + PRESENTATION + marker)
    text = replace_once(text, 'accountLines(subscribedProviders)', 'accountLines(subscriptionCards(subscribedProviders))')
    text = replace_once(text, '  function providerHasData(p) {', '  function providerHasData(p) {\n    if (!p) return false')
    text = replace_once(text, '    var stats = syncedStatsFor(String(record.id))', '''    var slot = presentationOnly(record.id)
    if (slot) {
      if (!hermesId(record.id) || record.schemaVersion !== 1 || record.readOnly !== true
          || (record.credentialProvider !== "openai-codex" && record.credentialProvider !== "gemini")) return null
      record = hermesCleanRecord(record)
      if (!record) return null
    }
    var stats = slot ? null : syncedStatsFor(String(record.id))''')
    text = replace_once(text, '      providerName: String(record.name || record.id),\n      ready: record.ready === true || synced,', '''      providerName: slot ? accountHeading(record.id) : String(record.name || record.id),
      readOnly: slot,
      credentialProvider: slot ? record.credentialProvider : "",
      iconId: slot ? (record.credentialProvider === "gemini" ? "hermes-gemini" : "codex") : "",
      ready: record.ready === true || synced,''')
    text = replace_once(text, 'tierLabel: String(record.tierLabel || ""),', 'tierLabel: displayTier(record),')
    text = accounts.codex_lines(text, replace_once)
    text = replace_once(text, '      providerMap[String(record.id)] = providerSnapshot(record)',
                        '      if (!presentationOnly(record.id)) providerMap[String(record.id)] = providerSnapshot(record)')
    text = replace_once(text, '        var stats = snapshotProviders[providerId] || {}',
                        '        if (presentationOnly(providerId)) continue\n        var stats = snapshotProviders[providerId] || {}')
    return replace_once(text, 'var command = ["omarchy-agent-usage-update"]',
                        f'var command = ["/usr/bin/python3", "-IB", home + "/.local/share/a-la-carchy/native-agents/{version}/update.py"]')


def stage_plugin(root, out, series):
    source = root / 'shell/plugins/agents'
    plugin = out / 'plugin'
    target = plugin / 'ui'
    manifest = json.loads((source / 'manifest.json').read_bytes())
    if manifest['id'] != 'omarchy.agents' or manifest['entryPoints']['barWidget'] != 'Panel.qml':
        raise ValueError('expected native Agents plugin')
    shutil.copyfile(HERE / 'update.py', out / 'update.py')
    with (root / 'bin/omarchy-agents-core').open('rb') as binary:
        (out / 'base.sha256').write_text(hashlib.file_digest(binary, 'sha256').hexdigest() + '\n')
    version = hashlib.sha256(b''.join(hashlib.sha256(p.read_bytes()).digest() for p in sorted(out.iterdir()))).hexdigest()[:24]
    (out / 'version').write_text(version + '\n')
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('manifest.json'))
    # The native agy icon is for Antigravity, not a Gemini API credential.
    for suffix, color in [('', '#fff'), ('-light', '#111')]:
        (target / 'assets' / f'hermes-gemini{suffix}.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            f'<title>Gemini</title><path fill="{color}" '
            'd="M12 0Q13 11 24 12Q13 13 12 24Q11 13 0 12Q11 11 12 0Z"/></svg>\n')
    manifest['name'] = manifest['barWidget']['displayName'] = 'Agents (measured history)'
    manifest['omarchy'] = {**manifest.get('omarchy', {}), 'clonedFrom': manifest['id']}
    manifest['omarchy'].pop('clonePaths', None)
    manifest['id'] = 'alacarchy.native-agents-history'
    calendar_panel.install(target, series)
    main = native_main((source / 'Main.qml').read_text(), version)
    (target / 'Main.qml').write_text(calendar_panel.main(main))
    agent = replace_once((source / 'Agent.qml').read_text(),
                         'if ((root.agentId === "local") !== (parsed && parsed.id === "local")) {',
                         'if (!parsed || parsed.id !== root.agentId) {')
    (target / 'Agent.qml').write_text(agent)
    # The native imports target siblings in the built-in plugin tree.
    panels = source.parent / 'panels'
    shutil.copyfile(panels / 'elsewhen/Model.js', target / 'Reorder.js')
    shutil.copyfile(panels / 'tailscale/TailscaleIcon.qml', target / 'TailscaleIcon.qml')
    panel = replace_once((source / 'Panel.qml').read_text(), '"../panels/elsewhen/Model.js"', '"Reorder.js"')
    panel = replace_once(panel, 'import "../panels/tailscale" as Tailscale\n', '')
    panel = replace_once(panel, 'Tailscale.TailscaleIcon {', 'TailscaleIcon {')
    (target / 'Panel.qml').write_text(calendar_panel.panel(accounts.panel(panel, replace_once)))
    (target / 'LocalStatistics.qml').write_text(accounts.router((source / 'LocalStatistics.qml').read_text(), replace_once))
    # Qt caches both component URLs and the filenames in an imported directory.
    # Keep relative imports together and give changed builds a fresh directory.
    digest = hashlib.sha256()
    for path in sorted(target.rglob('*')):
        if path.is_file():
            digest.update(path.relative_to(target).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    folder = 'ui_' + digest.hexdigest()[:16]
    target.rename(plugin / folder)
    manifest['entryPoints']['barWidget'] = folder + '/Panel.qml'
    (plugin / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    subprocess.run([root / 'bin/omarchy-plugin-validate', plugin], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--series', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    root = args.source.resolve(strict=True)
    out = args.out.absolute()
    out.mkdir(mode=0o700)
    build_core(root, out, args.series, args.check)
    stage_plugin(root, out, args.series)


if __name__ == '__main__':
    main()
