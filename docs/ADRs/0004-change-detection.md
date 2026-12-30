# ADR 0004: Review changes across updates without automatic repair

## Status

Accepted 2026-12-29. Applies to the read-only interface in [ADR 0002](0002-native-review.md).

## Context

The [terminal compatibility review](../quattro-current-audit.md) used `ac7ea1ea12fe` on December 5, 2026. The first review catalog at `3bb404595` is [1,129 upstream commits later](https://github.com/omacom/omarchy/compare/ac7ea1ea12feaaa77a281d6e1aa79fe29b60b258...3bb4045950d5d7d476295912c3ee306acb59a776). That counts upstream history, not missing features. For example, [#23644](https://github.com/omacom/omarchy/pull/23644) dropped Pinta from preinstalls, but a user can still have it installed. Our optional package list, the shipped catalog and the installed package database are three different things. Launcher review in the Rust release is inventory-only. A matching filename does not prove a file was shipped or may be deleted.

## Decision

- Make a bounded, machine-readable observation with stable IDs, schema version, catalog reference and explicit unknowns. Compare actual observations, not only the package version: a development checkout can change without a package upgrade. A reference commit is not proof of the installed revision.
- Separate known stock candidates from other installed packages. Compare recognized web launchers conservatively. Regional and personalized installations can differ from the reference. A difference prompts review; it is never a removal recommendation by itself.
- Show saved clipboard selection separately from evidence of stored history. Distinguish saved settings from runtime enforcement, missing data from unreadable data, and a recovery journal from proof a change is still owned. Never infer safety from a failed probe.
- Keep snapshots local, small and explicit. Do not include URLs, history entries, credentials, vault data, arbitrary command lines or file contents. Do not read clipboard or recent-file contents. Do not upload a report or start an update. No scan silently saves, overwrites or advances the user's baseline. A snapshot is not an actionable profile or a backup.
- Compare like observations by ID. Show previous and current values. Distinguish changed values from unknown, newly covered and no-longer-covered observations. A partial or incompatible report must not appear to be a clean scan. Changes in coverage are not proof of installation, deletion or activity. No automatic reapplication.

## Alternatives and consequences

Version-only triggers miss local drift. Continuous monitoring costs resources and can create sensitive history. A manual review after an update can miss transient events, but avoids a daemon and lets the user decide when to retain a baseline. Automatic remediation would risk undoing intentional changes.

A future write path must preserve the existing distinction between reversible settings and permanent cleanup. Revalidate state before changing anything, verify the result, and refuse to restore over unrelated edits. No deletion is implied by a change report.

## Updating the catalog

The [Rust report](../../src/review.rs) and the [launcher digests](../../src/launchers.sha256) use the same Omarchy revision. When refreshing it, compare the reference `applications/*.desktop` files and `bin/omarchy-remove-preinstalls` with the old revision. Review additions, departures, handler formats and regional exceptions before changing the pin. Preserve an ID only if the observation still means the same thing. A changed meaning needs a new ID and a new catalog, or a schema change if the formats cannot be compared safely. Do not expand package actions as part of a catalog refresh.

Run the [installed comparison](../../native/README.md#repeat-the-installed-test) with the new reference. Keep a previous-catalog example in the [comparison tests](../../tests/review.rs) so a change of coverage cannot be mistaken for user activity.

## Acceptance checks

Use a private home, package database and launcher fixtures. Across two inventories, identify a newly installed stock candidate, preserve a customized launcher, surface a changed privacy choice without resetting it, and produce no additional differences when comparing equivalent states. Exercise missing, malformed, excessive and unsupported input; compare files before and after; verify the real Rust output loads in the Qt window. Test narrow and wide layouts, keyboard use, light and dark themes, fallback language and failure recovery. Do not treat an isolated fixture as live desktop qualification.
