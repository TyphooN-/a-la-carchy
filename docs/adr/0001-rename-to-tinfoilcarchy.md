# ADR 0001: Rename the repository to `tinfoilcarchy` after the Rust rewrite

## Status

Superseded 2027-01-01 by [ADR 0005](../ADRs/0005-retirement.md). The proposed rename was not performed. Original decision accepted 2026-12-01.

## Context

A La Carchy began as a fork of an Omarchy desktop configurator. The Rust rewrite changes the product's center of gravity to a privacy and debloat checklist: review settings, toggle them with Space, persist the choices, and approve one batch at the end. The current checkout and remote identity still describe the legacy project and are needed while the rewrite and recovery paths are unfinished.

## Drivers

- **Must:** Finish and verify the Rust rewrite against the active Omarchy development channel before renaming the repository.
- **Must:** Preserve existing Git history, attribution, and applicable notices. A new name does not erase provenance.
- **Should:** Give the rewritten utility a distinct identity without unnecessarily breaking existing links or upgrade paths.

## Considered Options

- **Keep `a-la-carchy`.** No rename migration, but the name would keep conflating the new utility with the legacy configurator.
- **Rename it now.** Establishes the new identity sooner, but makes in-flight source, documentation, verification, and support links harder to follow.
- **Rename it after the Rust rewrite is verified.** Allows a single coordinated cutover, at the cost of keeping the old name during development.

Keeping the hosted fork relationship and moving to an independent repository are separate alternatives. The former retains the existing upstream association; the latter makes the new project's identity clearer but requires checking how hosting metadata, issues, releases, links, and history would carry forward. Neither fork option is accepted by this record.

## Decision

Rename `a-la-carchy` to `tinfoilcarchy` once the complete Rust rewrite has passed its compatibility, migration, and verification gates.

## Consequences

- Until then, keep the repository, remote, and package/command names unchanged. This record does not authorize an external rename, fork detachment, repository migration, or history rewrite.
- At cutover, review repository links, release/install instructions, and how users find existing configuration and recovery records. If package or command names change too, provide an explicit compatibility or migration path before removing the old entry points.
- Decide whether to retain the fork relationship separately, before carrying out any repository move or detachment.

## Related

- [Rust migration coverage](../rust-migration.md)
- [Omarchy source audit](../omarchy-privacy-audit.md)
