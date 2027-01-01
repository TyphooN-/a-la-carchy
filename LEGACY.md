# Recovering settings from an older A La Carchy install

**Recovery reference only.** Both the Bash configurator and [Rust utility](README.md) are retired. The commands here describe the original owners of older changes. See [the retirement decision](docs/ADRs/0005-retirement.md) and [historical migration coverage](docs/rust-migration.md).

The Blood successor checks **GNOME/GTK recents records only**. Start with `bloody-omarchy recovery`, then `bloody-omarchy recents plan restore` for a supported v1 record. Keep the matching original version for Nautilus, LocalSearch and other older changes. Do not run both tools at once or delete or fabricate a record to resolve a conflict.

## Before changing anything

- Keep the original checkout, backup files and unresolved journals until recovery is verified. A journal identifies a specific original and a managed target; deleting it is not a rollback.
- Run `a-la-carchy scan --details` for a local inventory. Compare any supported Restore preview before deciding. Do not force a restore over newer user edits or recreate user files from stock defaults to bypass a refusal.
- Check any old menu or keybinding that still invokes the removed script. Edit or remove your own shortcut deliberately; installing the Rust binary does not rewrite launcher, Hyprland or shell configuration.

## Owned settings

| Older action | Recovery path |
|---|---|
| GNOME/GTK recent-file recording | `a-la-carchy recents plan restore`, then `a-la-carchy recents restore` if the preview is correct. Supported version-1 journals restore the original setting and GTK files, even after changing the default file manager. Existing history is not purged. |
| Nautilus thumbnail recording | `a-la-carchy thumbnails plan restore`, then `a-la-carchy thumbnails restore`. These need the supported Nautilus/default-dconf environment. Neither action clears the cache. |
| Dedicated LocalSearch indexing | Start with `a-la-carchy indexing review`. It is read-only. The [original privacy controller](extras/privacy/control.py) still owns legacy indexing restoration; use the matching reviewed checkout and inspect the journal, saved units and masks first. |
| Kernel hardening | `a-la-carchy scan --details` compares a bounded set of runtime keys and old drop-ins. The [original hardening controller](extras/hardening/control.py) owns legacy restoration. A matching file is not proof of ownership or boot precedence. |
| Launcher set aside by an earlier Rust test build | `a-la-carchy webapps` lists recognized `.desktop.alc-hidden` entries without moving them. No automated Hide/Restore is available. Preserve and inspect the paths before any manual recovery. |
| Other configuration, display, keyboard, theme, hardware or power controls | Use the [feature audit](docs/quattro-current-audit.md) to find native alternatives and limits. If you need to recover an existing managed edit, consult the exact old checkout and its preimages; the Rust utility does not adopt those edits. |

The separate recovery helpers can show syntax with `python3 -I -B extras/privacy/control.py --help` and `python3 -I -B extras/hardening/control.py --help`. Use the original version that owns a journal if it differs from this tree. Restore is not permission to purge, change services globally or reinstall old software.

## History and separate integrations

The historical Bash README and source remain in [Git history](https://github.com/TyphooN-/a-la-carchy/tree/72594d2ee95166273e28b146092cb05d8d212c35). They are recovery references, not current download-and-run instructions. Never run a moving script from a URL to recover settings.

The [Agents clone](extras/agents-clone/README.md), [Supersonic widget](extras/supersonic/README.md) and [Folio integration](extras/folio/README.md) have separate version, installation and activation requirements. They are not installed or toggled by the Rust configurator.
