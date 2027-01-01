# A La Carchy (retired)

**This fork retired on January 1, 2027.** [Upstream A La Carchy](https://github.com/DanielCoffey1/a-la-carchy) had retired long before then. We continued maintaining this fork independently.

New privacy and change-review work continues in [Bloody Omarchy](https://github.com/TyphooN-/bloody-omarchy), a separate CLI written in Blood. Keep this checkout for existing installations and recovery. Don't use it for a new installation.

Keep your original checkout and unresolved records. Read the [retirement decision](docs/ADRs/0005-retirement.md) and [recovery guide](LEGACY.md) before changing anything. The commands below describe the retired Rust and Qt tools, not the successor.

**Compatibility references:** The [terminal feature audit](docs/quattro-current-audit.md) covers Omarchy `quattro` at [`ac7ea1ea12fe`](https://github.com/omacom/omarchy/commit/ac7ea1ea12feaaa77a281d6e1aa79fe29b60b258). The [read-only review catalog](docs/ADRs/0004-change-detection.md) uses `3bb404595` for package and launcher comparisons. Neither identifies your installed revision. Updating the catalog does not expand the list of allowed package changes.

## See what changed

[A La Carchy Review](native/README.md) is an optional Qt Quick window. Open it before an update, then press **R** to rescan and **C** to see differences. **U** shows checks that could not be verified. Closing the window discards the opening scan. The window cannot apply changes or clear history.

For a comparison across restarts, use a new private file in a directory you own. With the Rust binary on `PATH`:

```sh
(umask 077; set -C; a-la-carchy review > before.json)
# After the update, choose the JSON comparison or the optional window:
a-la-carchy review --compare < before.json
a-la-carchy-review --compare < before.json
```

Only a plain `review` snapshot can serve as a baseline. Keep it private: it includes installed-app and privacy choices, though not history contents or launcher URLs. A missing or unreadable setting is not proof that recording stopped. See the [checks, limits and build instructions](native/README.md).

## Review and apply

The Bash configurator and its download-and-run launcher are retired. From a local checkout with Rust 1.85 or newer and Cargo:

```sh
cargo run --locked -- scan --details
cargo run --locked
```

The locked build uses `rustix` for Linux filesystem and UID checks, Serde/JSON and Base64 for structured records, and `sha2` to check Folio package and launcher digests. Add `--offline` after `--locked` if the locked crates are already cached. The running utility does not download packages or contact the network during scans.

In an ANSI terminal, the second command opens the checklist. Use Tab or Left/Right to move between categories, Up/Down to move within a category, and Space to toggle each action. `[X]` means staged; `[ ]` means leave it alone. `D` opens read-only details, `S` saves your choices without applying them, and `Q` quits. Without a terminal the program runs a scan.

Press `A` to review the entire selection, then type the exact phrase shown to apply. Enter alone cancels. A confirmed batch saves the choices before applying them. Earlier operations are not undone if a later one fails; permanent deletion runs last. Package changes still have Pacman's own confirmation.

Saved choices reopen automatically from `~/.config/a-la-carchy/selections.json` (or a supported `XDG_CONFIG_HOME` under your HOME). This is a private versioned file of choices, not a record of applied state or permission to apply again. `profile preview` resolves those choices against current state. `profile apply` requires a terminal and a fresh review and confirmation. A new profile starts with every action unchecked.

Scan and preview inspect package metadata, selected paths, settings and ownership records. The detailed scan checks clipboard storage and browser extension registration by presence only, without following symbolic links. It does not read history, vaults or browser profiles or establish whether an extension or clipboard recorder is active. These are observations at scan time, not guarantees against concurrent edits.

## Use KeePassXC instead of 1Password

Use the **Apps** category. `a-la-carchy passwords` shows the local package inventory and migration guide without a transaction.

1. If KeePassXC is missing, stage **Install KeePassXC** and review the batch. It uses your configured Arch `extra` repository without refreshing databases or running a full update. If Pacman can't preview a clean install, use your normal Omarchy update workflow first. Cancel at Pacman if it proposes replacements, upgrades or unexpected additions.
2. Open the KeePassXC vault yourself and verify that you can recover it. This tool never imports, exports, backs up or deletes a vault. Preserve any existing account and recovery material until you are ready.
3. Stage **Use KeePassXC for the Passwords shortcut** to replace the stock launcher. The confirmed action changes only the reviewed personal `hypr/bindings.lua` template. A running compositor may reload it; the tool never calls the compositor or edits Omarchy defaults. **Restore the stock Passwords shortcut** removes the exact managed override. If your Lua files are customized or unsupported, `a-la-carchy shortcut` prints a manual override instead. Configure KeePassXC's own locking; Omarchy's 1Password lock hook is separate.
4. After you can open and recover the KeePassXC vault, stage **Remove 1Password**. Type the requested vault-readiness phrase only when you've verified access. The removal can't be previewed until KeePassXC is already installed; use a separate batch for initial installation. Omarchy's unmodified shortcut can offer to reinstall 1Password. This is a package-only removal: it does not call Omarchy's 1Password remover or clean up browser registrations, extensions, account data or profiles.

You can choose individual optional apps to remove. The current list is LibreOffice, LocalSend, Obsidian, and Pinta. Nothing is preselected. No automatic orphan cleanup, package cascades, firewall changes, or history purges. A dependency conflict stops removal. Removing LibreOffice does not erase your documents; LocalSend removal does not prove its firewall rules were removed. Review the final package-manager prompt, which can reflect concurrent changes that an earlier preview could not see.

## Prevent Signal's startup pointer snap

In **Desktop**, stage **Prevent Signal startup pointer snap**, press `A` to review, and confirm. This optional Hyprland Lua rule stops `signal` and `signal-desktop` windows from taking focus through an activation request. It leaves global cursor and focus settings, other apps, and deliberately raising an existing Signal window unchanged.

On the supported stock Omarchy Lua template, A La Carchy appends the rule to your personal `hypr/hyprland.lua` after the defaults. **Remove A La Carchy's Signal rule** removes only that exact addition and restores the original file bytes. Other loader edits are left alone, including the earlier personal Signal workaround. Close other config editors before applying. Hyprland may reload the file automatically; A La Carchy does not call the compositor or restart Signal. Profiles saved before this option load with both new actions unchecked.

## Review web app launchers

Open **Launchers** or run `a-la-carchy webapps` for a read-only list. The first Rust release cannot stage, preview, or apply launcher moves. A launcher marked **Set aside** is an existing `.desktop.alc-hidden` file; the release leaves it where it found it.

The list checks recognized, user-owned, top-level entries under `~/.local/share/applications`. It accepts the stock direct HTTP(S) launcher and the HEY and Zoom handlers, omits unsupported entries and symbolic links, and does not print or open URLs. It makes no changes to launcher files, icons, default handlers, browser data, or shortcuts. Custom `XDG_DATA_HOME` is outside this inventory's scope.

If an earlier test build saved a launcher action in `selections.json`, this release refuses to open or run the profile instead of silently dropping that action and applying the rest. To keep your other choices, set only the `"hide"` or `"restore"` values under `webapps` to `null` in that profile, then reopen it. This does not move or restore any launcher.

## Command line

```text
a-la-carchy scan [--details]
a-la-carchy review [--compare]
a-la-carchy profile preview|apply
a-la-carchy passwords
a-la-carchy clipboard
a-la-carchy plan keepassxc
a-la-carchy plan 1password
a-la-carchy plan debloat pinta localsend
a-la-carchy apply <same target>
a-la-carchy webapps
a-la-carchy recents plan stop|restore|purge
a-la-carchy recents stop|restore|purge
a-la-carchy recents check-folio
a-la-carchy thumbnails plan stop|restore|purge
a-la-carchy thumbnails stop|restore|purge
a-la-carchy indexing review
a-la-carchy shortcut
a-la-carchy shortcut [plan] use|restore
a-la-carchy signal [plan] enable|restore
```

`plan` is safe to script; `apply` requires a terminal and cannot be piped or auto-confirmed. Scan exits `0` when package inventory succeeds, even if individual observations are `Unknown`; inspect each row to see what was actually checked. A scan with an unavailable inventory or a plan with unusable preconditions exits `1`. Invalid commands return `2`; declining a preview returns `3`. Package changes require the normal OS approval flow, and success requires fresh package-state readback. The package manager supplies transaction locking and may run its configured hooks. A La Carchy doesn’t rewrite package configuration, install policy, or credentials.

For a build/install check without adding a binary to your usual install directory, set `scratch` to a fresh directory you own and run `cargo install --path . --root "$scratch" --locked --offline --bin a-la-carchy`, then `"$scratch/bin/a-la-carchy" --help`. This does not activate Omarchy integration or apply changes.

## Migration and audit

Use **Recording** for Stop and Restore, and **Cleanup** for deletion. The detailed scan lists recents, indexing and thumbnail journals by presence only. If you used the old **Recent file recording** control, stage **Restore saved GNOME/GTK recents** and review the batch, or use `a-la-carchy recents plan restore`. The preview checks a version-1 journal against the selected HOME/XDG layout and fixed GNOME and GTK 3/4 settings. It names the targets without printing saved file contents and refuses drift, unsafe files and unsupported dconf layouts.

Run `a-la-carchy recents check-folio` to see whether the fixed system launcher and executable match the root-owned [legacy Folio privacy manifest](extras/folio/README.md). The check returns `1` when it cannot establish the match, for example on stock Folio without the manifest or when the launcher is overridden in the current XDG search path. A match does not prove package authenticity, the default file manager, or the active recording policy. Nothing is launched, installed, or changed.

**Stop new GNOME/GTK recents** (`recents stop`, preview with `recents plan stop`) uses the fixed GNOME setting and GTK 3/4 settings in the standard local Hyprland/dconf session. After `STOP`, it saves the supported originals before changing settings and verifies the installed values. It leaves existing history intact and does not stop recording by applications that ignore those settings, including stock Folio without a separately verified native policy.

Use **Restore saved GNOME/GTK recents settings** (`recents restore`), then type `RESTORE`, to recover a supported version-1 journal created by either controller. Restore still works when the default file manager changes. It restores the saved override or schema default, restores original GTK bytes or removes an originally absent managed file, and retires the journal only after readback. Close other editors first; the legacy lock coordinates cooperating writers, not every application. Drift and unsupported attributes can cause a refusal. A partial change keeps the journal for review or retry. An interrupted write can leave a hidden `.alacarchy-` temporary file beside `settings.ini`; inspect it privately rather than treating it as history or as the journal.

Choose **Stop new Nautilus thumbnails** or preview with `a-la-carchy thumbnails plan stop`. `thumbnails stop` requires a terminal and `STOP`. It saves the old setting in a compatible version-1 journal before setting `never`, then checks the explicit and effective values. An existing journal goes to recovery first; a setting already at `never` is left alone. No cache is opened or deleted, and other apps can still generate thumbnails.

Use `a-la-carchy thumbnails plan restore` for a read-only preview of either a Rust or legacy Nautilus thumbnail journal. `thumbnails restore` requires `RESTORE` in a terminal. Stop and Restore require Nautilus as the default folder handler, the account's standard Omarchy session and default dconf configuration. Both recheck preconditions under the shared operation lock. Restore recovers the explicit setting or removes the override and removes the journal only after readback. Close other editors first: checking a setting is not an atomic transaction with unrelated writers. These commands neither open nor restart any application or change the folder handler.

**Purge** is a separate action. Preview with `recents plan purge` or `thumbnails plan purge`, close applications that can recreate the files, and type `PURGE` only if you intend to delete what was previewed. The commands only cover the shared GTK index and standard thumbnail image sizes under the default user data/cache paths. They do not read history contents, change recording settings, touch browser data, remove backups, or securely wipe storage. No deleted history is backed up. If another application changes the files, review a new preview; multiple deletions are not atomic.

`a-la-carchy indexing review` shows what the old LocalSearch control saved for its two units, flags a recorded interrupted Restore, and reports whether each fixed user mask is present, absent, unexpected, or unreadable. It never contacts systemd or opens the index. A matching link or saved state does not prove the service is stopped or that it is safe to resume recovery. The legacy controller still owns all changes.

`a-la-carchy clipboard` reviews the saved stock plugin selection and three clipboard storage paths. To disable capture or clear old entries, review the output and use Omarchy's native controls. Disabling capture leaves existing history; Clear History does not erase manually opened copies or other applications’ storage.

The detailed scan separates four running kernel values from their fixed legacy A La Carchy sysctl drop-ins. It checks root-owned files against the exact old templates without printing their bodies. A match does not prove journal ownership or what will apply after reboot; other drop-ins and their precedence are not evaluated. The scan never writes sysctls.

- [What was ported and what remains](docs/rust-migration.md)
- [Omarchy privacy and security source review](docs/omarchy-privacy-audit.md)
- [Recover settings from an older install](LEGACY.md). Keep unresolved journals and the original checkout. The standalone recovery controllers still own legacy indexing and hardening writes. The Rust binary never runs them.
- [Agents clone](extras/agents-clone/README.md) and [Supersonic widget](extras/supersonic/README.md) remain separate integrations, not checklist actions.
- [Architecture decisions](docs/ADRs/README.md): the proposed rename and Rust/Qt roadmap were superseded by [retirement](docs/ADRs/0005-retirement.md).

The Rust configurator remains public domain. The optional Qt window, including its Omarchy starter files, is [MIT-licensed](native/LICENSE).
