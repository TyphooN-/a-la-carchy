# Native Agents with local measurements

This is a private overlay, not a replacement for Omarchy's installed tools. `stage.py` needs a compatible Omarchy source tree with its matching `bin/omarchy-agents-core`, the Go toolchain and cached modules, and the adjacent `local-router-stats` helpers. It refuses unexpected source markers and writes only to a **new** output directory. It does not select a widget, run any collectors or change shell settings.

## Build and test

In an offline sandbox with private HOME, HERMES_HOME and XDG directories, no live profile mounts, and a writable private TMPDIR, run from this directory:

```sh
series=$(python3 -IB -c 'print("ab" * 32)')
python3 -IB stage.py --source "$source" --out "$out" --series "$series" --check
NATIVE_AGENTS_TEST_BIN="$out/omarchy-agents-core" python3 -IB test_observed.py
node test_panel.js "$out/plugin"
```

The test series is synthetic. For deployment use a separate build with the independently verified 64-hex `cloudSeries` for the selected successor journal, not the test value. Keep the versioned non-plugin files together under `~/.local/share/a-la-carchy/native-agents/<version>/`. The `plugin/` directory is a user clone named `alacarchy.native-agents-history`. Validate it and back up the existing shell layout before selecting it **instead of** the other Agents widget. Use the shell's config mechanism under the Omarchy update lock. Restore the previous selection to roll back; never replace or delete the journal. A change in the installed core's SHA-256 makes the clone use the stock updater until rebuilt.

The panel and its dependencies live in a versioned `ui_<digest>/` directory. Read `entryPoints.barWidget` from `manifest.json` and install the whole plugin together. A new directory lets the running shell load changed QML without changing the widget ID or its settings.

## Accounting and display

- Native collectors own totals. For matched multi-day Hermes details, measured daily cells from the last seven local dates are **split out of** the native balance. Unknown time stays undated. A different series, profile, timezone, a reset or an overdraw cannot convert an unverified balance into daily usage. Same-day native rows are already dated.
- Saved `hermesPlanLabels` map full inventory IDs to Business Standard or Business Premium. Labels are local, not proof of billing. Codex uses the same bar and reset time as other providers. Hover over a row to see the percentage used. Matching both reset clocks suppresses a redundant display only, not the native usage owner.
- Verified Gemini credentials appear as read-only **Gemini (Hermes)** rows labeled **Google AI Studio API**. The info icon explains why no quota is available. The local router has its own section. Account slots, legacy roll-ups and router observations do not add to token totals or sync.
- The bar shows the icon and today's native count without a prefix. The Agents title, activity and actions stay pinned above the scrolling history. Token labels use decimal K/M/B/T with one decimal place; stored counts, chart values and rates remain unscaled.
- Observed History starts on **All**. **Local** shows aligned llama.cpp router days (total tokens only). **Cloud** shows measured cloud deltas validated against the selected series in `successor/history.json`. All combines the two for Total; the other metrics use Cloud. Selecting Local preserves the cloud metric for the return trip. These samples never add to provider totals. Partial counts carry `+`; `?` is missing, not a measured zero. Sample coverage, native-only providers, timezones and update times can make this calendar differ from the bar.
- Prompt and generation speeds use current-task readings when available. Engine averages are labeled separately and may bridge an empty reading for less than a minute per phase on the same worker. A missing rate is `—`, not zero. Stale live observations cannot supply speeds.
- The widget prepares a chart once at startup and on a date change using only local files. Opening shows the last matching chart while the worker revalidates the projection, then watches for replacement. Closing detaches the watchers and releases the full worker report; only the rendered aggregates and their date context survive. A changed date, source, timezone or selection invalidates the snapshot. Expired clock keys are never used for new calculations.
- Vibe Studios uses `omarchy-studio` for Theme and Game, and the supported `omarchy-agent --pick --prompt` path for Plugin and App. Test the argument lists without launching a provider.
- After selection, check that the shell has one enabled Agents plugin, the native scan cache identifies the selected measured series, and dated amounts agree between the scan, published provider and panel. Compare timestamps: the journal and native updater refresh independently.
