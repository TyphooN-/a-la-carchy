# ADR 0005: Retire this A La Carchy fork; keep recovery available

Accepted 2027-01-01. Supersedes [the rename](../adr/0001-rename-to-tinfoilcarchy.md) and [the Rust/Qt direction](0002-native-review.md). The principles of [upstream ownership](0003-upstream-ownership.md) and [explicit change review](0004-change-detection.md) still apply.

## Scope

The [original upstream project](https://github.com/DanielCoffey1/a-la-carchy) retired long before this fork. Work continued here independently. The date above marks only the end of active development on `TyphooN-/a-la-carchy`.

## Decision

Keep this repository at its existing name as a reference for installed versions, old records and rollback. New privacy and change-review work lives in [Bloody Omarchy](https://github.com/TyphooN-/bloody-omarchy). Its implementation and tests use Blood. It does not launch this repository's programs, import its code or replay saved selections.

The successor scans by default and compares against an explicitly supplied snapshot. It can read the final plain schema-1 `review` format and restore supported v1 GNOME/GTK recents records. Changing recording preferences and deleting the shared GTK index require separate decisions. Folio owns its own history and previews. Historical checks in an imported snapshot do not enable retired actions.

## Existing installations

- Keep the matching checkout, journals, lock files, installation manifests and original backups. Do not move private state to the new project or recreate a missing lock. For an unsupported record, stop and consult [the original recovery paths](../../LEGACY.md).
- Use only one controller at a time. A successful restore retires that record. The old controller does not understand new Blood records.
- Nautilus, LocalSearch services, old hardening rules, Hyprland overrides and managed desktop installations stay with their original recovery tools. The new CLI does not adopt those changes or delete shared thumbnails.
- Application, shell, Agents and other desktop work belongs in Omarchy or its owning project. This decision does not say that a particular port has landed or that a running desktop has switched to it.

Retirement changes the maintenance destination. It does not uninstall software, delete data, change a remote, or rewrite history. The instructions retained here describe the old releases only.
