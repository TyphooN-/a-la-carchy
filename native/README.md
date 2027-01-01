# A La Carchy Review

**Retired.** This page documents the historical Qt window. The separate `bloody-omarchy` CLI does not require it. See [retirement and recovery](../docs/ADRs/0005-retirement.md).

![The Changes filter shows the clipboard setting, Folio recording, Omacut and an edited launcher in a synthetic desktop](../screenshots/review.png)

Review what changed on an Omarchy desktop without applying anything. The window starts a local scan on launch. After changing a setting or updating the desktop, press **R**, then **C**. Select a row to see the previous value, what the check actually measured and where to investigate. The opening snapshot stays in memory until you quit. Rescanning never accepts a change for you.

## Build and run

From the repository root, as a regular desktop user, with Rust 1.85 or newer, Cargo, CMake 3.21 or newer, a C++17 compiler, Qt 6 (base, declarative, Quick Controls, Test and SVG), a font and the platform plugin for your session:

```sh
cmake -S native -B target/review-build -DCMAKE_BUILD_TYPE=Release
cmake --build target/review-build --parallel
ctest --test-dir target/review-build --output-on-failure --no-tests=error
cmake --install target/review-build --prefix "$PWD/target/review"
target/review/bin/a-la-carchy-review
```

The install command stages the pair, launcher entry, icon and license inside the ignored `target` tree, not on your desktop. Choose an empty prefix. The window invokes only the `a-la-carchy` beside it, never another installation on `PATH`. Keep them together. Set `CARGO_NET_OFFLINE=true` for the build if the locked crates are cached. The [terminal checklist](../README.md#review-and-apply) still builds without Qt.

## Compare across restarts

In a directory you control, use a fresh filename and check the first command succeeded before using the snapshot. `set -C` protects an existing regular file from shell redirection.

```sh
(umask 077; set -C; target/review/bin/a-la-carchy review > before.json)
# After the update, use either interface:
target/review/bin/a-la-carchy-review --compare < before.json
target/review/bin/a-la-carchy review --compare < before.json
```

The GUI expects a **regular file redirected to stdin**, not a pipe or a filename argument. The CLI also accepts a pipe. With `--compare`, every rescan uses the supplied snapshot. To accept the current state, explicitly save a new plain `review` under a different name. A comparison is not itself a snapshot. Keep reports private: even without URLs, history contents or account details they reveal software and settings. There is no upload, scheduled scan, auto-repair or automatic snapshot file.

| Key | Action |
| --- | --- |
| ↑ / ↓ | Select a check |
| ← / → | Move between groups |
| Page Up / Page Down | Scroll the details of the selected check |
| R | Rescan, keeping the original comparison point |
| C | Show changes and new checks after a comparison |
| U | Show unknown or unverified checks |
| Esc | Close help or return to all checks |
| ? | Show or hide keyboard shortcuts |
| Q | Quit with help closed |

The window follows Omarchy's palette, rounding, text size and language changes. English and Danish are included. Untranslated strings fall back to English; right-to-left locales mirror the layout.

## Read the results

- **Privacy and recovery:** the saved clipboard selection is separate from its storage paths. The scanner checks metadata for the clipboard history, image and opened-copy locations, shared GTK recents, thumbnail directory and three recovery journals. A path's presence is neither proof of activity nor permission to undo anything.
- **Folio:** the six rows reflect saved choices in `folio/privacy.json` under the supported config home. `Unset` means a readable settings object lacks a choice. A missing or unreadable file gives `Unknown`. These rows do not verify enforcement in Files or the chooser. The CLI's `recents check-folio` checks a different, legacy package manifest.
- **Packages:** `pacman -Q` supplies local installation state. The 12 candidates from Remove Preinstalls are separate from the five other app checks. An installed app may have been added intentionally. A failed package query leaves the package rows unknown. The catalog is not the transaction allowlist.
- **Launchers:** 16 reference web launchers are checked by name, supported format and exact file digest in `~/.local/share/applications`. A different version or regional install can differ legitimately. `Set aside` denotes an existing `.desktop.alc-hidden` file; `Conflict` means both recognized forms exist. Unsupported layouts and ambiguous entries can be unknown. The scanner never opens a URL or moves a file. Use `a-la-carchy webapps` for the broader list of recognized names.

`review` returns a single schema-1 JSON object with `catalog` and `rows`. A row has `id`, `section`, `label`, `value` and `detail`. Compare by stable `id`, not order or localized text. A comparison adds `previousCatalog`, the number of `retired` checks and per-row `change` and, where available, `before`. Saved labels and instructions are never rendered. Both interfaces limit reports to 64 KiB and 256 rows.

`Changed` and `Unchanged` compare known observations. `Unverified` means at least one side was unknown. Across catalog revisions, `New check` and the retired count describe coverage, not installs or removals. A changed launcher match can reflect a new reference. No confirmed changes does not rule out unknowns. A baseline with missing IDs at the same catalog, invalid values, extra fields, duplicate IDs or an unsupported schema fails rather than displaying a clean report. The CLI returns 0 for a valid report even with unknowns, 1 on a failed review and 2 for invalid arguments.

## Repeat the installed test

The Qt tests run offscreen. For the installed comparison, also use Python 3, Bubblewrap with unprivileged user namespaces, Pacman and a local Git checkout containing the pinned Omarchy source. Point `OMARCHY_REPO` at that repository. No branch switch or network access is required.

```sh
fixture=$(mktemp -d)
git -C "$OMARCHY_REPO" archive 3bb4045950d5d7d476295912c3ee306acb59a776 applications bin/omarchy-remove-preinstalls | tar -x -C "$fixture"
python3 -IB tests/review-native.py target/review "$fixture" --picture "$fixture/changes.png"
```

The test runs the installed binaries without a host home, session bus or network. It checks the actual package and launcher catalog, introduces four changes, compares twice against the same saved bytes, compares against a fresh snapshot and renders the Changes filter. It checks the synthetic home before and after, and watches the clipboard history, GTK history and recents journal for file opens. Inspect the optional PNG separately for layout. This is an isolated test, not a check of a running desktop.

See [ADR 0002](../docs/ADRs/0002-native-review.md), [ADR 0003](../docs/ADRs/0003-upstream-ownership.md) and [ADR 0004](../docs/ADRs/0004-change-detection.md) for scope, alternatives and compatibility limits. The Qt sources derive from Omarchy's application starter; see [LICENSE](LICENSE).
