# ADR 0002: Keep the Rust core and build a native review window

## Status

Accepted 2026-12-29. [ADR 0001](../adr/0001-rename-to-tinfoilcarchy.md) still governs naming and cutover. No repository move, fork detachment or replacement of the existing command follows from this decision.

## Context

A La Carchy started as a desktop configurator. Omarchy now owns many of those settings. Reimplementing them gives us a second copy of each menu, along with the job of keeping it current. The [legacy audit](../quattro-current-audit.md) already distinguishes a stock alternative from an exact replacement for a setting we previously managed.

A user still needs to know what changed since their last review, what may be recording data, which applications came with the desktop, and what they can undo. An update can change more than one of those answers.

## Decision

Ship an optional, standalone **A La Carchy Review** window using the [Omarchy C++ and Qt Quick conventions](https://github.com/omacom/omarchy/blob/3bb4045950d5d7d476295912c3ee306acb59a776/default/agents/skills/omarchy-make-app/SKILL.md). Follow theme and language changes, support keyboard navigation, and keep slow work off the UI thread. Keep the terminal checklist available independently of Qt. Give both interfaces one Rust source of observations through a bounded, versioned JSON command, not by parsing terminal text.

The first window is read-only. It explains findings, uncertainty, the responsible application and the next safe manual check. It cannot invoke Apply, execute a recommendation, elevate, start an update, change a plugin or clear history. A scan is local and on demand. No background service, network check, automatic cleanup, telemetry or aggregate “privacy score”. See [ADR 0004](0004-change-detection.md) for comparisons.

| Responsibility | Where it belongs |
| --- | --- |
| Inventory, change review, limitations, recovery hints | Rust observations and native review window |
| Personal policy changes, exact package preview, ownership journals, confirmation and readback | Existing Rust terminal paths; never silently adopt another tool's changes |
| KeePassXC migration and reversible Passwords shortcut | Keep. Installing a package does not migrate a vault; verify recovery separately. |
| Recording, restoration, deletion | Distinct actions. Stopping future recording leaves past data. Restoration cannot undelete history. |
| Web launchers and optional software | Identify stock versus local differences conservatively. Prefer upstream selection and management. |
| Folio, clipboard, hardware, displays and appearance | Send users to native controls where available. Keep old journals and recovery paths for non-equivalent settings. |
| Agents usage, Supersonic and device activity monitoring | Independent integrations, outside the scanner and review process |

The [stock 1Password service remover](https://github.com/omacom/omarchy/blob/3bb4045950d5d7d476295912c3ee306acb59a776/bin/omarchy-remove-service-1password) removes extension registrations and local account data. Our package-only retirement is intentionally narrower. Do not substitute one for the other, inspect vaults or claim a backup exists.

## Alternatives and consequences

- Another full rewrite would put tested package safeguards, saved profiles and recovery at risk. Retaining Rust requires an explicit compatibility contract between the two executables.
- A permanent bar plugin would put this work in the long-running shell. A separate window can exit completely, fail independently and run without installing a plugin.
- A general configurator or a third-party fork would increase overlap. [ADR 0003](0003-upstream-ownership.md) records the alternatives and contribution targets.

Any future graphical writes need a separate decision and tests for preconditions, exact preview, fresh consent, cancellation, scope, partial failure, drift refusal and verified readback. Saved intent is never authorization. Retire a legacy path only after establishing equivalent behavior and an explicit migration or recovery route.
