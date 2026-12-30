# ADR 0003: Contribute at the owner rather than fork a debloater

## Status

Accepted 2026-12-29. Repository and PR states below are observations on that date, not promises about current releases. The comparison used the [production Marketplace catalog](https://plugins.omarchy.org/catalog.json), project sources and GitHub pull requests. A listing or verification badge is not a safety review. No third-party remover was installed to make this decision.

## Context and alternatives

| Candidate at review | What is worth keeping | Why not use it as the base? |
| --- | --- | --- |
| [Black Ops](https://github.com/brightwalker25/omarchy-black-ops/tree/0173721cd40fc212ab6469804b82df2ad689b267) | Detect changes to protections after an Omarchy update. Closest privacy counterpart. | Its master switch covers DNS, network identity, telemetry and browser policies and can undo adopted settings. Prefer explicit per-item ownership. Manual setup, unverified listing. |
| [Web App Manager](https://github.com/EF-Code/omarchy-webapp-manager/tree/93a9c9e5cad211b516d557b649171db4ee703e50) | Marketplace-verified native launcher manager with format checks, staged installation and Trash for individual removal. A good place to contribute a stock/edited/no-match preview. | Its job is managing launchers, not reviewing system policy. Don't duplicate its installer or treat Trash as a backup. |
| [omarchy-debloat](https://github.com/Praveensenpai/omarchy-debloat/tree/6ba11fe11d5943f5ac068b66051211360eed7848) | Rust catalog of packages, launchers, autostart entries and agent stubs, with dry-run support. | Its package remover attempts `pacman -Rns --noconfirm` and falls back to `-R --noconfirm`. Our exact package scope and final Pacman prompt matter. |
| [Privacy Devices](https://github.com/bolens/omarchy-privacy-devices/tree/2532a56d590737ec460d2a4b9d8c5c4c44cdc666) | Dedicated indicators for microphone, camera, location, screen sharing and recording. Support that work independently. | Live device monitoring belongs in the shell, not an on-demand review. |
| [OmaPrivacy](https://github.com/Daetrek/omaprivacy/tree/d003c1dd68e03ee07e04dfa9c7ae9ea42e9b6e83) | Separates overview, permissions, activity and protection; useful native UI reference. | PipeWire monitoring, permission-store controls and keeping an activity log are outside our scope. |

Use these as design references. Preserve the applicable license and attribution for any borrowed code. The Omarchy app scaffold is MIT-licensed; retain its notice separately from the existing Rust project.

## Decision

**Folio owns Files and the file chooser.** Our [submitted Folio Settings PR #439](https://github.com/omacom/folio/pull/439) at `f7c6f1a22` already addresses this. It separates showing Recents, recording opens, clearing only Folio's history, and an explicitly confirmed combined stop-and-clear operation. It also separates browsing thumbnails from reading and saving disk previews, folder-sort memory, opened plugin items and integration controls. Do not build another preferences writer. Where supported, direct users to **Ctrl+, → Privacy** in Files or the chooser.

The local topic, published fork and PR head matched. The PR was open and unapproved. [Six later main commits](https://github.com/omacom/folio/compare/e01caf38cd971a7d06b93513cadd9817468d108d...f7c6f1a223fc6ab49a8313d48599d43727b0e429) merged cleanly in an isolated Git projection, not a runtime test. The [upstream Test run](https://github.com/omacom/folio/actions/runs/51813485194) awaited maintainer approval; no jobs started. Don't conflate this with a failing test, released support, or the older sidebar-only [#242](https://github.com/omacom/folio/pull/242). `recents check-folio` checks a legacy package manifest. Its absence proves neither that Settings is missing nor that recording is on. GNOME/GTK policy alone cannot attest to application behavior.

**Omarchy owns preinstall removal.** Against [`quattro` at `3bb404595`](https://github.com/omacom/omarchy/tree/3bb4045950d5d7d476295912c3ee306acb59a776), [Remove Preinstalls](https://github.com/omacom/omarchy/blob/3bb4045950d5d7d476295912c3ee306acb59a776/bin/omarchy-remove-preinstalls) supplies a Google service keep-list, but the [web-app helper](https://github.com/omacom/omarchy/blob/3bb4045950d5d7d476295912c3ee306acb59a776/bin/omarchy-webapp-remove-all) matches launch commands. Personal apps can match too ([issue #4830](https://github.com/omacom/omarchy/issues/4830)).

1. Help refresh [DanielCoffey1's #23568](https://github.com/omacom/omarchy/pull/23568) first. The head `fb8bd53c0` conflicted in one file, at the Google exception. Preserve both rules: remove only exact shipped copies and keep listed services. Test pristine, edited, user-created, symlinked and retained entries, including icons. Leave the standalone remove-all command alone.
2. Handle [terminal launchers](https://github.com/omacom/omarchy/blob/3bb4045950d5d7d476295912c3ee306acb59a776/bin/omarchy-tui-remove-all) separately. The web-app proposal does not cover them. The bulk command matches personal `xdg-terminal-exec` wrappers but misses the shipped `omarchy-launch-tui btop` entry. An isolated run removed a personal launcher and its icon while leaving Activity Monitor behind. Use the same exact-copy check in Remove Preinstalls and leave the standalone bulk commands alone. Track [#13013](https://github.com/omacom/omarchy/pull/13013) for warnings and [#9703](https://github.com/omacom/omarchy/pull/9703) for refresh behavior.
3. Prefer native selection over a second installer. [Multi-select #8923](https://github.com/omacom/omarchy/pull/8923) at `97bd6fa23` conflicted in six paths in the same comparison. Reassess current code and overlapping contributions before reviving that larger change.

## Consequences

We tested the web and terminal fixes as two private patches in that order on `quattro` at `0d6a2bc82`. The six focused shell suites passed 115 checks together. They cover cancellation, Google exceptions, HEY and Zoom, personal icons, replacement entries and links. A removed or changed template leaves the local copy intact. A same-name identical copy cannot be distinguished from stock unless separately recorded. Comparing and unlinking are not one atomic operation. These limits are further reasons not to expose bulk removal in the review window.

Prepare small, independently testable changes against current upstream. Discuss them with the existing authors before starting competing work. A private patch is not a PR, and this decision does not authorize publishing, changing another author's branch, deploying, installing packages or editing the live desktop. Our review remains useful even if none of the proposals land.
