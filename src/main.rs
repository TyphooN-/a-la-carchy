mod audit;
mod batch;
mod checklist;
mod desktop_entry;
mod desktop_session;
mod folio;
mod history;
mod hypr_config;
mod indexing;
mod json_object;
mod localfs;
mod native;
mod packages;
mod privacy_journal;
mod profile;
mod recents;
mod review;
mod shortcut;
mod signal;
mod webapps;

use packages::{
    Consent, Fault, KEEPASS, ONE_PASSWORD, OPTIONAL, PackageIo, Packages, Pacman, Plan, Request,
};
use rustix::fd::{AsFd, BorrowedFd};
use std::ffi::OsString;
use std::io::{self, BufRead, BufReader, IsTerminal, Read, Write};
use std::process::ExitCode;

const FAILED: u8 = 1;
const USAGE: u8 = 2;
const DECLINED: u8 = 3;
const VAULT_NEXT: &str = "Next: open your KeePassXC vault and check recovery access.";

#[derive(Debug, PartialEq, Eq)]
enum Action {
    Start,
    Scan(bool),
    Review(bool),
    Profile(bool),
    Passwords,
    Plan(Request),
    Apply(Request),
    WebApps,
    RecentsStop(bool),
    RecentsRestorePreview,
    RecentsRestore,
    ThumbnailStop(bool),
    ThumbnailRestorePreview,
    ThumbnailRestore,
    Purge(history::Kind, bool),
    IndexingReview,
    Clipboard,
    FolioCheck,
    Shortcut,
    ShortcutChange(shortcut::Change, bool),
    SignalChange(signal::Change, bool),
    Help,
    Version,
}

fn parse(args: &[&str]) -> Result<Action, &'static str> {
    Ok(match args {
        [] => Action::Start,
        ["scan"] => Action::Scan(false),
        ["scan", "--details"] => Action::Scan(true),
        ["review"] => Action::Review(false),
        ["review", "--compare"] => Action::Review(true),
        ["profile", "preview"] => Action::Profile(false),
        ["profile", "apply"] => Action::Profile(true),
        ["passwords"] => Action::Passwords,
        ["webapps"] => Action::WebApps,
        ["webapps", ..] => return Err(webapps::READ_ONLY),
        ["recents", "plan", "stop"] => Action::RecentsStop(false),
        ["recents", "stop"] => Action::RecentsStop(true),
        ["recents", "plan", "restore"] => Action::RecentsRestorePreview,
        ["recents", "restore"] => Action::RecentsRestore,
        ["recents", "plan", "purge"] => Action::Purge(history::Kind::Recents, false),
        ["recents", "purge"] => Action::Purge(history::Kind::Recents, true),
        ["recents", "check-folio"] => Action::FolioCheck,
        ["recents", ..] => {
            return Err(
                "Use recents plan restore, recents plan stop, or recents plan purge to preview; omit plan to confirm. Use recents check-folio for the legacy Folio manifest.",
            );
        }
        ["thumbnails", "plan", "restore"] => Action::ThumbnailRestorePreview,
        ["thumbnails", "restore"] => Action::ThumbnailRestore,
        ["thumbnails", "plan", "stop"] => Action::ThumbnailStop(false),
        ["thumbnails", "stop"] => Action::ThumbnailStop(true),
        ["thumbnails", "plan", "purge"] => Action::Purge(history::Kind::Thumbnails, false),
        ["thumbnails", "purge"] => Action::Purge(history::Kind::Thumbnails, true),
        ["thumbnails", ..] => {
            return Err(
                "Use thumbnails plan restore, thumbnails plan stop, or thumbnails plan purge to preview; omit plan to confirm.",
            );
        }
        ["indexing", "review"] => Action::IndexingReview,
        ["indexing", ..] => return Err("Use indexing review. It is read-only."),
        ["clipboard"] => Action::Clipboard,
        ["clipboard", ..] => return Err("Use clipboard without options. It is read-only."),
        ["shortcut"] => Action::Shortcut,
        ["shortcut", verb @ ("use" | "restore")]
        | ["shortcut", "plan", verb @ ("use" | "restore")] => Action::ShortcutChange(
            if *verb == "use" {
                shortcut::Change::Use
            } else {
                shortcut::Change::Restore
            },
            args.len() == 2,
        ),
        ["signal", verb @ ("enable" | "restore")]
        | ["signal", "plan", verb @ ("enable" | "restore")] => Action::SignalChange(
            if *verb == "enable" {
                signal::Change::Enable
            } else {
                signal::Change::Restore
            },
            args.len() == 2,
        ),
        ["signal", ..] => {
            return Err(
                "Use signal plan enable or signal plan restore to preview; omit plan to confirm.",
            );
        }
        ["help" | "--help" | "-h"] => Action::Help,
        ["--version" | "-V"] => Action::Version,
        [verb @ ("plan" | "apply"), item, names @ ..] => {
            let request = match (*item, names) {
                ("keepassxc", []) => Request::InstallKeePass,
                ("1password", []) => Request::RetireOnePassword,
                ("debloat", names)
                    if !names.is_empty()
                        && names.iter().all(|n| OPTIONAL.iter().any(|(id, _)| id == n)) =>
                {
                    Request::RemoveOptional(names.iter().map(|s| (*s).to_owned()).collect())
                }
                _ => {
                    return Err(
                        "Choose keepassxc, 1password, or debloat followed by exact optional-app names.",
                    );
                }
            };
            if *verb == "plan" {
                Action::Plan(request)
            } else {
                Action::Apply(request)
            }
        }
        _ => return Err("Unrecognized command or options."),
    })
}

fn help(out: &mut impl Write) -> io::Result<()> {
    writeln!(out, "A La Carchy — Privacy & debloat\n")?;
    writeln!(
        out,
        "  a-la-carchy                      Stage changes in the terminal checklist"
    )?;
    writeln!(
        out,
        "  a-la-carchy scan [--details]      Inspect; no changes"
    )?;
    writeln!(
        out,
        "  a-la-carchy review                Print a read-only JSON snapshot"
    )?;
    writeln!(
        out,
        "  a-la-carchy review --compare      Compare a prior JSON snapshot from stdin"
    )?;
    writeln!(
        out,
        "  a-la-carchy profile preview      Review saved choices; no changes"
    )?;
    writeln!(
        out,
        "  a-la-carchy profile apply        Review and confirm saved choices"
    )?;
    writeln!(
        out,
        "  a-la-carchy passwords            Get the KeePassXC switch guide"
    )?;
    writeln!(
        out,
        "  a-la-carchy clipboard            Review Omarchy clipboard history and policy"
    )?;
    writeln!(
        out,
        "  a-la-carchy plan keepassxc        Preview installing KeePassXC"
    )?;
    writeln!(
        out,
        "  a-la-carchy plan 1password        Preview removing 1Password packages"
    )?;
    writeln!(
        out,
        "  a-la-carchy plan debloat APP...   Preview removing selected optional apps"
    )?;
    writeln!(
        out,
        "  a-la-carchy apply <same target>   Review, confirm, and apply in a terminal"
    )?;
    writeln!(
        out,
        "  a-la-carchy webapps              List supported user web app launchers (read-only)"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents plan stop                Preview GNOME/GTK settings"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents stop                     Confirm stopping new recents"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents plan restore             Preview saved settings"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents restore                  Confirm GNOME/GTK recovery"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents check-folio              Check the legacy Folio manifest"
    )?;
    writeln!(
        out,
        "  a-la-carchy thumbnails plan stop            Preview the Nautilus setting"
    )?;
    writeln!(
        out,
        "  a-la-carchy thumbnails stop                 Confirm stopping new thumbnails"
    )?;
    writeln!(
        out,
        "  a-la-carchy thumbnails plan restore         Preview legacy thumbnail recovery"
    )?;
    writeln!(
        out,
        "  a-la-carchy thumbnails restore              Confirm one setting's recovery"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents plan purge              Preview shared GTK history deletion"
    )?;
    writeln!(
        out,
        "  a-la-carchy thumbnails plan purge           Preview thumbnail image deletion"
    )?;
    writeln!(
        out,
        "  a-la-carchy recents|thumbnails purge        Confirm permanent deletion"
    )?;
    writeln!(
        out,
        "  a-la-carchy indexing review                Review legacy LocalSearch evidence"
    )?;
    writeln!(
        out,
        "  a-la-carchy shortcut              Print a manual KeePassXC override"
    )?;
    writeln!(
        out,
        "  a-la-carchy shortcut [plan] use|restore    Review your stock Lua binding"
    )?;
    writeln!(
        out,
        "  a-la-carchy signal [plan] enable|restore   Manage the Signal-only window rule"
    )?;
    writeln!(out, "\nOptional apps (exact package names):")?;
    for (id, label) in OPTIONAL {
        writeln!(out, "  {id:18} {label}")?;
    }
    writeln!(
        out,
        "\nNo arguments off-terminal runs a read-only scan. See README for limits."
    )
}

struct TerminalInput<'fd>(BorrowedFd<'fd>);

impl Read for TerminalInput<'_> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        rustix::io::read(self.0, bytes).map_err(Into::into)
    }
}

/// Bypass the global stdin buffer and do not read ahead of the response line.
fn terminal_line(fd: BorrowedFd<'_>) -> BufReader<TerminalInput<'_>> {
    BufReader::with_capacity(1, TerminalInput(fd))
}

fn input(out: &mut impl Write, stdin: &mut impl BufRead, label: &str) -> io::Result<String> {
    write!(out, "{label}")?;
    out.flush()?;
    let mut bytes = Vec::new();
    stdin.take(257).read_until(b'\n', &mut bytes)?;
    if bytes.len() > 256 || (!bytes.is_empty() && !bytes.ends_with(b"\n")) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Incomplete or oversized response; nothing applied.",
        ));
    }
    let text = String::from_utf8(bytes).map_err(|_| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "Invalid response; nothing applied.",
        )
    })?;
    Ok(text.trim_matches([' ', '\t', '\r', '\n']).to_owned())
}

fn fresh_confirmation(out: &mut impl Write, label: &str) -> io::Result<String> {
    let stdin = io::stdin();
    out.flush()?;
    rustix::termios::tcflush(&stdin, rustix::termios::QueueSelector::IFlush)
        .map_err(io::Error::from)?;
    input(out, &mut terminal_line(stdin.as_fd()), label)
}

fn show_plan(out: &mut impl Write, approval: &Plan, request: &Request) -> io::Result<()> {
    writeln!(out, "\nPreview: {}", approval.action_summary())?;
    if approval.empty() {
        return writeln!(out, "  Nothing to change for this selection.");
    }
    for (verb, name) in approval.changes() {
        writeln!(out, "  {verb:6} {name}")?;
    }
    match request {
        Request::InstallKeePass => {
            writeln!(
                out,
                "  KeePassXC does not import or migrate your vault here."
            )?;
            writeln!(
                out,
                "  Pacman may download packages. No database refresh or full upgrade."
            )?;
            writeln!(
                out,
                "  Cancel at Pacman if it proposes replacing or changing installed packages."
            )?;
        }
        Request::RetireOnePassword => {
            writeln!(
                out,
                "  First open your vault in KeePassXC and check your recovery access."
            )?;
            writeln!(
                out,
                "  Vault files, browser extensions, and account data are not edited."
            )?;
            writeln!(
                out,
                "  See 'shortcut' for the stock password shortcut replacement."
            )?;
        }
        Request::RemoveOptional(_) => {
            writeln!(
                out,
                "  Only the listed packages; no dependency cascade or history purge."
            )?;
            writeln!(
                out,
                "  Pacman will refuse if other installed packages depend on them."
            )?;
        }
    }
    writeln!(out, "  This tool has not made changes.")
}

fn passwords_guide(
    out: &mut impl Write,
    installed: Option<&Packages>,
) -> io::Result<Option<Request>> {
    writeln!(out, "\nSwitch to KeePassXC")?;
    let next = if let Some(installed) = installed {
        let has_keepass = installed.contains_key(KEEPASS);
        let old: Vec<_> = ONE_PASSWORD
            .iter()
            .copied()
            .filter(|name| installed.contains_key(*name))
            .collect();
        if has_keepass {
            writeln!(out, "  KeePassXC: already installed")?;
        } else {
            writeln!(out, "  KeePassXC: not installed")?;
        }
        if old.is_empty() {
            writeln!(out, "  1Password: no recognized packages installed")?;
        } else {
            writeln!(out, "  1Password: {}", old.join(", "))?;
        }
        if !has_keepass {
            writeln!(out, "  Next: preview installing KeePassXC from Arch extra.")?;
            writeln!(out, "  Preview: a-la-carchy plan keepassxc")?;
            Some(Request::InstallKeePass)
        } else if !old.is_empty() {
            writeln!(out, "  {VAULT_NEXT}")?;
            writeln!(out, "  Preview removal: a-la-carchy plan 1password")?;
            Some(Request::RetireOnePassword)
        } else {
            writeln!(out, "  No package changes needed.")?;
            None
        }
    } else {
        writeln!(
            out,
            "  Package inventory unavailable. No package changes offered."
        )?;
        None
    };
    out.write_all(
        concat!(
            "  Check recovery access yourself; this does not copy your vault.\n",
            "  Review the Passwords binding: a-la-carchy shortcut\n",
            "  Without an override, Omarchy can offer 1Password again.\n",
            "  Browser extensions, account data, and locking are separate.\n",
        )
        .as_bytes(),
    )?;
    Ok(next)
}

fn change(
    out: &mut impl Write,
    stdin: &mut impl BufRead,
    pm: &impl PackageIo,
    request: Request,
    mutate: bool,
) -> Result<u8, Failure> {
    let plan = packages::plan(pm, request.clone())?;
    show_plan(out, &plan, &request)?;
    if !mutate || plan.empty() {
        return Ok(0);
    }
    let (expected, message, consent) = if plan.requires_vault() {
        (
            "VAULT READY",
            "If you can open your KeePassXC vault and have recovery access, type VAULT READY (Enter cancels): ",
            Consent::VaultReady,
        )
    } else {
        (
            "y",
            "Continue to Pacman's transaction prompt? [y/N] ",
            Consent::General,
        )
    };
    let answer = input(out, stdin, message)?;
    if answer != expected {
        writeln!(out, "Cancelled. No changes made by A La Carchy.")?;
        return Ok(DECLINED);
    }
    packages::apply(pm, plan, consent)?;
    writeln!(out, "\nDone. Verified the requested package state locally.")?;
    if request == Request::InstallKeePass {
        writeln!(out, "{VAULT_NEXT}")?;
        writeln!(out, "Review the Passwords binding: a-la-carchy shortcut")?;
    }
    Ok(0)
}

fn safe_apply() -> Result<(), Fault> {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() || !io::stderr().is_terminal() {
        return Err(Fault(
            "Apply requires an interactive terminal. Use the read-only preview instead.".into(),
        ));
    }
    if audit::desktop_uid().is_none() {
        return Err(Fault("Start as your desktop user, not as root.".into()));
    }
    Ok(())
}

fn webapps_list(out: &mut impl Write) -> Result<u8, Failure> {
    writeln!(out, "\nOmarchy web app launchers (read-only)")?;
    let Some(apps) = webapps::Launchers::open()? else {
        writeln!(out, "  No standard user applications directory found.")?;
        return Ok(0);
    };
    let entries = apps.list()?;
    if entries.is_empty() {
        writeln!(out, "  No supported top-level launchers found.")?;
        return Ok(0);
    }
    for (name, state) in entries {
        writeln!(out, "  {:9}  {name}", state.label())?;
    }
    Ok(0)
}

fn indexing_review(out: &mut impl Write) -> Result<u8, Failure> {
    indexing::Review::inspect()?.show(out)?;
    Ok(0)
}

fn clipboard_review(out: &mut impl Write) -> Result<u8, Failure> {
    Ok(if audit::clipboard(out)? { 0 } else { FAILED })
}

fn recents_stop(
    out: &mut impl Write,
    stdin: &mut impl BufRead,
    apply: bool,
) -> Result<u8, Failure> {
    if apply {
        safe_apply()?;
    }
    let (plan, session) = recents::Stop::inspect()?;
    if !apply {
        writeln!(out, "Preview only. No settings changed.")?;
    }
    plan.show(out)?;
    if !apply {
        return Ok(0);
    }
    if input(out, stdin, "Type STOP to continue, or Enter to cancel: ")? != "STOP" {
        writeln!(out, "Cancelled. No changes made by A La Carchy.")?;
        return Ok(DECLINED);
    }
    plan.apply(session)?;
    writeln!(
        out,
        "Saved and verified the GNOME/GTK settings. Existing history preserved."
    )?;
    Ok(0)
}

fn recents_restore_preview(out: &mut impl Write) -> Result<u8, Failure> {
    match recents::Plan::inspect()? {
        Some(plan) => plan.show(out)?,
        None => writeln!(out, "No legacy recents journal found. Nothing changed.")?,
    }
    Ok(0)
}

fn purge(
    out: &mut impl Write,
    stdin: &mut impl BufRead,
    kind: history::Kind,
    apply: bool,
) -> Result<u8, Failure> {
    if apply {
        safe_apply()?;
    }
    let plan = history::Plan::inspect(kind)?;
    plan.show(out)?;
    if plan.is_empty() {
        return Ok(0);
    }
    if !apply {
        writeln!(out, "  Preview only. Nothing removed.")?;
        return Ok(0);
    }
    let answer = input(
        out,
        stdin,
        "Type PURGE to permanently remove these files, or Enter to cancel: ",
    )?;
    if answer != "PURGE" {
        writeln!(out, "Cancelled. Nothing removed.")?;
        return Ok(DECLINED);
    }
    plan.apply()?;
    writeln!(out, "Verified removal of the selected local files.")?;
    Ok(0)
}

fn recents_restore(out: &mut impl Write, stdin: &mut impl BufRead) -> Result<u8, Failure> {
    safe_apply()?;
    let Some(plan) = recents::Plan::inspect()? else {
        writeln!(out, "No legacy recents journal found. Nothing changed.")?;
        return Ok(0);
    };
    let session = plan.restore_session()?;
    plan.show_restore(out)?;
    if input(out, stdin, "Type RESTORE to continue, or Enter to cancel: ")? != "RESTORE" {
        writeln!(out, "Cancelled. No changes made by A La Carchy.")?;
        return Ok(DECLINED);
    }
    plan.restore(session)?;
    writeln!(out, "Restored and verified the saved GNOME/GTK settings.")?;
    Ok(0)
}

fn thumbnails_stop(
    out: &mut impl Write,
    stdin: &mut impl BufRead,
    apply: bool,
) -> Result<u8, Failure> {
    if apply {
        safe_apply()?;
    }
    let (plan, session) = recents::ThumbnailStop::inspect()?;
    if !apply {
        writeln!(out, "Preview only. No settings changed.")?;
    }
    plan.show(out)?;
    if !apply || !plan.needs_change() {
        return Ok(0);
    }
    if input(out, stdin, "Type STOP to continue, or Enter to cancel: ")? != "STOP" {
        writeln!(out, "Cancelled. No changes made by A La Carchy.")?;
        return Ok(DECLINED);
    }
    plan.apply(session)?;
    writeln!(
        out,
        "Saved and verified the Nautilus setting. Existing cache preserved."
    )?;
    Ok(0)
}

fn thumbnails_restore_preview(out: &mut impl Write) -> Result<u8, Failure> {
    match recents::ThumbnailPlan::inspect()? {
        Some(plan) => plan.show(out)?,
        None => writeln!(out, "No legacy thumbnails journal found. Nothing changed.")?,
    }
    Ok(0)
}

fn thumbnails_restore(out: &mut impl Write, stdin: &mut impl BufRead) -> Result<u8, Failure> {
    safe_apply()?;
    let Some(plan) = recents::ThumbnailPlan::inspect()? else {
        writeln!(out, "No legacy thumbnails journal found. Nothing changed.")?;
        return Ok(0);
    };
    let session = plan.restore_session()?;
    plan.show_restore(out)?;
    if input(out, stdin, "Type RESTORE to continue, or Enter to cancel: ")? != "RESTORE" {
        writeln!(out, "Cancelled. No changes made by A La Carchy.")?;
        return Ok(DECLINED);
    }
    if plan.restore(session)? {
        writeln!(out, "Restored and verified the Nautilus thumbnail setting.")?;
    } else {
        writeln!(out, "Restored and verified: the original was already set.")?;
    }
    Ok(0)
}

fn check_folio(out: &mut impl Write) -> Result<u8, Failure> {
    folio::check().map_err(Failure::Folio)?;
    folio::show(out)?;
    Ok(0)
}

fn print_shortcut(out: &mut impl Write) -> io::Result<()> {
    writeln!(
        out,
        "For the pinned Omarchy quattro Lua config, review and add to your"
    )?;
    writeln!(
        out,
        "personal hypr/bindings.lua. This command makes no edits.\n"
    )?;
    writeln!(out, "{}", shortcut::LUA)
}

fn shortcut_change(
    out: &mut impl Write,
    stdin: &mut impl BufRead,
    pm: &impl PackageIo,
    change: shortcut::Change,
    apply: bool,
) -> Result<u8, Failure> {
    if apply {
        safe_apply()?;
    }
    let Some(plan) = shortcut::Plan::inspect(change)? else {
        writeln!(out, "The binding file is already in the requested state.")?;
        return Ok(0);
    };
    if change == shortcut::Change::Use {
        shortcut::require_keepass(pm)?;
    }
    plan.show(out)?;
    if !apply {
        writeln!(out, "Preview only. Nothing was written.")?;
        return Ok(0);
    }
    if input(out, stdin, "Type APPLY to apply, or Enter to cancel: ")? != "APPLY" {
        writeln!(out, "Cancelled. Nothing was written.")?;
        return Ok(DECLINED);
    }
    plan.apply(pm)?;
    writeln!(out, "Verified the shortcut change.")?;
    Ok(0)
}

fn signal_change(out: &mut impl Write, change: signal::Change, apply: bool) -> Result<u8, Failure> {
    if apply {
        safe_apply()?;
    }
    let Some(plan) = signal::preview(out, change)? else {
        return Ok(0);
    };
    if !apply {
        writeln!(out, "Preview only. Nothing was written.")?;
        return Ok(0);
    }
    if fresh_confirmation(out, "Type APPLY to apply, or Enter to cancel: ")? != "APPLY" {
        writeln!(out, "Cancelled. Nothing was written.")?;
        return Ok(DECLINED);
    }
    plan.apply()?;
    writeln!(out, "Verified: {}", change.title())?;
    Ok(0)
}

#[derive(Debug)]
enum Failure {
    Io(io::Error),
    Package(Fault),
    WebApp(webapps::Error),
    LegacyRecovery(privacy_journal::Error),
    Folio(folio::Error),
}
impl std::fmt::Display for Failure {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(error) => write!(out, "Terminal I/O: {error}"),
            Self::Package(error) => write!(out, "{error}"),
            Self::WebApp(error) => write!(out, "{error}"),
            Self::LegacyRecovery(error) => write!(out, "{error}"),
            Self::Folio(error) => write!(out, "{error}"),
        }
    }
}
impl From<io::Error> for Failure {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}
impl From<Fault> for Failure {
    fn from(error: Fault) -> Self {
        Self::Package(error)
    }
}
impl From<webapps::Error> for Failure {
    fn from(error: webapps::Error) -> Self {
        Self::WebApp(error)
    }
}
impl From<privacy_journal::Error> for Failure {
    fn from(error: privacy_journal::Error) -> Self {
        Self::LegacyRecovery(error)
    }
}

fn run(action: Action) -> Result<u8, Failure> {
    let stdout = io::stdout();
    let stdin = io::stdin();
    let tty = stdout.is_terminal() && stdin.is_terminal() && io::stderr().is_terminal();
    let mut out = stdout.lock();
    let mut stdin = stdin.lock();
    let pm = Pacman;
    match action {
        Action::Start
            if tty
                && std::env::var_os("TERM")
                    .is_some_and(|term| !term.is_empty() && term != "dumb") =>
        {
            checklist::run(&mut out, &pm)
        }
        action @ (Action::Start | Action::Scan(_)) => {
            let inventory = pm.installed();
            audit::summary(
                &mut out,
                inventory.as_ref().ok(),
                action == Action::Scan(true),
            )?;
            if action == Action::Start && tty {
                writeln!(
                    out,
                    "The checklist needs an ANSI terminal. See a-la-carchy --help for plain-text commands."
                )?;
            }
            Ok(if inventory.is_ok() { 0 } else { FAILED })
        }
        Action::Review(compare) => {
            if compare && stdin.is_terminal() {
                return Err(Fault("Redirect a previous review snapshot into stdin.".into()).into());
            }
            review::write(&mut out, &pm, compare.then_some(stdin))?;
            Ok(0)
        }
        Action::Profile(apply) => batch::profile(&mut out, apply),
        Action::Passwords => {
            let inventory = pm.installed();
            passwords_guide(&mut out, inventory.as_ref().ok())?;
            Ok(if inventory.is_ok() { 0 } else { FAILED })
        }
        Action::WebApps => webapps_list(&mut out),
        Action::RecentsStop(apply) => recents_stop(&mut out, &mut stdin, apply),
        Action::RecentsRestorePreview => recents_restore_preview(&mut out),
        Action::RecentsRestore => recents_restore(&mut out, &mut stdin),
        Action::ThumbnailStop(apply) => thumbnails_stop(&mut out, &mut stdin, apply),
        Action::ThumbnailRestorePreview => thumbnails_restore_preview(&mut out),
        Action::ThumbnailRestore => thumbnails_restore(&mut out, &mut stdin),
        Action::Purge(kind, apply) => purge(&mut out, &mut stdin, kind, apply),
        Action::IndexingReview => indexing_review(&mut out),
        Action::Clipboard => clipboard_review(&mut out),
        Action::FolioCheck => check_folio(&mut out),
        Action::Help => {
            help(&mut out)?;
            Ok(0)
        }
        Action::Version => {
            writeln!(&mut out, "a-la-carchy {}", env!("CARGO_PKG_VERSION"))?;
            Ok(0)
        }
        Action::Shortcut => {
            print_shortcut(&mut out)?;
            Ok(0)
        }
        Action::ShortcutChange(change, apply) => {
            shortcut_change(&mut out, &mut stdin, &pm, change, apply)
        }
        Action::SignalChange(change, apply) => signal_change(&mut out, change, apply),
        Action::Plan(request) => change(&mut out, &mut stdin, &pm, request, false),
        Action::Apply(request) => {
            safe_apply()?;
            change(&mut out, &mut stdin, &pm, request, true)
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let action = args
        .iter()
        .map(|s| {
            s.to_str()
                .ok_or("Commands and package names must be UTF-8.")
        })
        .collect::<Result<Vec<_>, _>>()
        .and_then(|v| parse(&v));
    let status = match action {
        Err(message) => {
            let _ = writeln!(io::stderr().lock(), "{message} See a-la-carchy --help.");
            USAGE
        }
        Ok(action) => match run(action) {
            Ok(status) => status,
            Err(Failure::Io(err)) if err.kind() == io::ErrorKind::BrokenPipe => 0,
            Err(err) => {
                let _ = writeln!(io::stderr().lock(), "{err}");
                FAILED
            }
        },
    };
    ExitCode::from(status)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    #[test]
    fn cli_rejects_extra_flags_and_non_optional_targets() {
        assert!(parse(&["apply", "keepassxc", "--yes"]).is_err());
        assert!(parse(&["plan", "debloat", "hyprland"]).is_err());
        assert!(parse(&["plan", "debloat", "-Rns"]).is_err());
        assert!(parse(&["plan", "debloat"]).is_err());
        assert_eq!(parse(&["scan", "--details"]), Ok(Action::Scan(true)));
        assert_eq!(
            parse(&["plan", "debloat", "pinta", "pinta"]),
            Ok(Action::Plan(Request::RemoveOptional(
                ["pinta".into()].into()
            )))
        );
    }

    #[test]
    fn prompt_eof_empty_and_incomplete_input_never_approves() {
        let mut sink = Vec::new();
        assert_eq!(input(&mut sink, &mut &b""[..], "?").unwrap(), "");
        assert_eq!(input(&mut sink, &mut &b"\n"[..], "?").unwrap(), "");
        assert!(input(&mut sink, &mut &b"y"[..], "?").is_err());
        assert!(input(&mut sink, &mut &[b'y'; 257][..], "?").is_err());
    }

    #[test]
    fn password_menu_offers_at_most_one_transaction_in_order() {
        let mut pkg = Packages::new();
        pkg.insert("1password-cli".into(), "fixture".into());
        let mut out = Vec::new();
        assert_eq!(
            passwords_guide(&mut out, Some(&pkg)).unwrap(),
            Some(Request::InstallKeePass)
        );
        pkg.insert(KEEPASS.into(), "fixture".into());
        assert_eq!(
            passwords_guide(&mut out, Some(&pkg)).unwrap(),
            Some(Request::RetireOnePassword)
        );
        pkg.remove("1password-cli");
        assert_eq!(passwords_guide(&mut out, Some(&pkg)).unwrap(), None);
        assert_eq!(passwords_guide(&mut out, None).unwrap(), None);
    }

    #[test]
    fn verified_keepass_install_tells_the_user_to_check_the_vault_next() {
        struct MockPacman(std::cell::Cell<bool>);
        impl PackageIo for MockPacman {
            fn installed(&self) -> Result<Packages, Fault> {
                Ok(self
                    .0
                    .get()
                    .then(|| (KEEPASS.into(), "fixture".into()))
                    .into_iter()
                    .collect())
            }
            fn simulate(&self, _: &packages::Operation) -> Result<BTreeSet<String>, Fault> {
                Ok([KEEPASS.into()].into())
            }
            fn execute(&self, _: &packages::Operation) -> Result<(), Fault> {
                self.0.set(true);
                Ok(())
            }
        }

        let pm = MockPacman(std::cell::Cell::new(false));
        let guide = "Next: open your KeePassXC vault and check recovery access.";
        let cases = [(b"\n".as_slice(), DECLINED, false), (b"y\n", 0, true)];
        for (mut reply, code, installed) in cases {
            let mut out = Vec::new();
            let status = change(&mut out, &mut reply, &pm, Request::InstallKeePass, true);
            assert_eq!(status.ok(), Some(code));
            assert_eq!(pm.0.get(), installed);
            let text = String::from_utf8(out).unwrap();
            assert_eq!(text.contains(guide), installed, "{text}");
        }
    }

    #[test]
    fn password_guide_shows_only_the_next_package_action() {
        for (ids, next, expected, omitted) in [
            (
                Some(vec![]),
                Some(Request::InstallKeePass),
                "Next: preview installing KeePassXC",
                "plan 1password",
            ),
            (
                Some(vec!["1password-cli"]),
                Some(Request::InstallKeePass),
                "Next: preview installing KeePassXC",
                "plan 1password",
            ),
            (
                Some(vec![KEEPASS, "1password", "1password-cli"]),
                Some(Request::RetireOnePassword),
                "Next: open your KeePassXC vault",
                "plan keepassxc",
            ),
            (
                Some(vec![KEEPASS]),
                None,
                "No package changes needed.",
                "Preview:",
            ),
            (None, None, "No package changes offered.", "Preview:"),
        ] {
            let installed = ids.map(|ids| {
                ids.into_iter()
                    .map(|id| (id.to_owned(), "fixture".to_owned()))
                    .collect::<Packages>()
            });
            let mut out = Vec::new();
            assert_eq!(passwords_guide(&mut out, installed.as_ref()).unwrap(), next);
            let text = String::from_utf8(out).unwrap();
            assert!(text.contains(expected), "{text}");
            assert!(!text.contains(omitted), "{text}");
            assert!(text.contains("a-la-carchy shortcut") && text.contains("recovery access"));
            assert!(
                text.lines().all(|line| line.chars().count() <= 80),
                "{text}"
            );
        }
    }
}
