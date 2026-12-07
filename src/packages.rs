use std::collections::{BTreeMap, BTreeSet};
use std::io;

pub const KEEPASS: &str = "keepassxc";
const KEEPASS_REPO: &str = "extra/keepassxc";
pub const ONE_PASSWORD: &[&str] = &[
    "1password",
    "1password-beta",
    "1password-beta-bin",
    "1password-bin",
    "1password-cli",
];
pub const OPTIONAL: &[(&str, &str)] = &[
    ("libreoffice-fresh", "LibreOffice"),
    ("localsend", "LocalSend"),
    ("obsidian", "Obsidian"),
    ("pinta", "Pinta"),
];
const PACMAN: &str = "/usr/bin/pacman";
const OUTPUT_LIMIT: u64 = 1_048_576;

#[derive(Debug, PartialEq, Eq)]
pub struct Fault(pub String);

impl std::fmt::Display for Fault {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for Fault {}

pub type Packages = BTreeMap<String, String>;

pub trait PackageIo {
    fn installed(&self) -> Result<Packages, Fault>;
    fn simulate(&self, operation: &Operation) -> Result<BTreeSet<String>, Fault>;
    fn execute(&self, operation: &Operation) -> Result<(), Fault>;
}

pub struct Pacman;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Request {
    InstallKeePass,
    RetireOnePassword,
    RemoveOptional(BTreeSet<String>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Operation {
    kind: Kind,
    targets: BTreeSet<String>,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Install,
    Remove,
}

impl Operation {
    fn arguments(&self, preview: bool) -> Vec<&str> {
        let mut args = match (self.kind, preview) {
            (Kind::Install, true) => vec!["-Sp", "--print-format", "%n", "--needed"],
            (Kind::Install, false) => vec!["-S", "--needed"],
            (Kind::Remove, true) => vec!["-Rp", "--print-format", "%n"],
            (Kind::Remove, false) => vec!["-R"],
        };
        args.push("--");
        args.extend(self.targets.iter().map(String::as_str));
        args
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    request: Request,
    operation: Option<Operation>,
    affected: BTreeMap<String, Option<String>>,
}

impl Plan {
    pub fn empty(&self) -> bool {
        self.operation.is_none()
    }

    pub fn requires_vault(&self) -> bool {
        self.request == Request::RetireOnePassword && !self.empty()
    }

    pub fn action_summary(&self) -> &'static str {
        match &self.request {
            Request::InstallKeePass => {
                "Install KeePassXC from your configured Arch extra repository"
            }
            Request::RetireOnePassword => {
                "Remove 1Password packages after checking your KeePassXC vault"
            }
            Request::RemoveOptional(_) => "Remove only the optional packages you selected",
        }
    }

    pub fn changes(&self) -> impl Iterator<Item = (&'static str, &str)> {
        let verb = if self.request == Request::InstallKeePass {
            "Add"
        } else {
            "Remove"
        };
        self.affected.keys().map(move |name| (verb, name.as_str()))
    }
}

pub fn plan(io: &impl PackageIo, request: Request) -> Result<Plan, Fault> {
    let installed = io.installed()?;
    let targets: BTreeSet<String> = match &request {
        Request::InstallKeePass if !installed.contains_key(KEEPASS) => [KEEPASS_REPO.into()].into(),
        Request::InstallKeePass => BTreeSet::new(),
        Request::RetireOnePassword => {
            let found = present(&installed, ONE_PASSWORD.iter().copied());
            if !found.is_empty() && !installed.contains_key(KEEPASS) {
                return Err(Fault(
                    "Install KeePassXC and verify access to your vault before removing 1Password."
                        .into(),
                ));
            }
            found
        }
        Request::RemoveOptional(selected) => {
            if selected.is_empty()
                || selected
                    .iter()
                    .any(|name| !OPTIONAL.iter().any(|(id, _)| id == name))
            {
                return Err(Fault(
                    "Choose one or more exact package names from the optional-app list (see help)."
                        .into(),
                ));
            }
            present(&installed, selected.iter().map(String::as_str))
        }
    };
    if targets.is_empty() {
        return Ok(Plan {
            request,
            operation: None,
            affected: BTreeMap::new(),
        });
    }
    let kind = if request == Request::InstallKeePass {
        Kind::Install
    } else {
        Kind::Remove
    };
    let operation = Operation { kind, targets };
    let predicted = io.simulate(&operation)?;
    if kind == Kind::Install {
        if !predicted.contains(KEEPASS) || predicted.iter().any(|p| installed.contains_key(p)) {
            return Err(Fault("The install preview did not resolve a new KeePassXC install without changing installed packages. Run your normal Omarchy update or use the package manager to review the conflict, then retry.".into()));
        }
    } else if predicted != operation.targets {
        return Err(Fault(
            "Pacman's preview did not match the exact removal list. No packages changed.".into(),
        ));
    }
    let affected = predicted
        .into_iter()
        .map(|name| {
            let version = installed.get(&name).cloned();
            (name, version)
        })
        .collect();
    Ok(Plan {
        request,
        operation: Some(operation),
        affected,
    })
}

fn present<'a>(installed: &Packages, names: impl Iterator<Item = &'a str>) -> BTreeSet<String> {
    names
        .filter(|name| installed.contains_key(*name))
        .map(str::to_owned)
        .collect()
}

pub enum Consent {
    General,
    VaultReady,
}

pub fn apply(io: &impl PackageIo, displayed: Plan, consent: Consent) -> Result<(), Fault> {
    let Some(operation) = displayed.operation.as_ref() else {
        return Ok(());
    };
    if displayed.requires_vault() && !matches!(consent, Consent::VaultReady) {
        return Err(Fault("Removal requires confirmation that you can open your KeePassXC vault and have recovery access.".into()));
    }
    if plan(io, displayed.request.clone())? != displayed {
        return Err(Fault(
            "Packages changed since the preview. Review a new plan; this tool applied nothing."
                .into(),
        ));
    }
    if io.execute(operation).is_err() {
        return Err(Fault("Pacman did not complete successfully. Run scan to see current package state before retrying.".into()));
    }
    let now = io.installed().map_err(|_| Fault("Pacman returned success but the installed set could not be read back. Run scan before retrying.".into()))?;
    let verified = match &displayed.request {
        Request::InstallKeePass => displayed.affected.keys().all(|p| now.contains_key(p)),
        Request::RetireOnePassword => {
            now.contains_key(KEEPASS) && ONE_PASSWORD.iter().all(|p| !now.contains_key(*p))
        }
        Request::RemoveOptional(_) => displayed.affected.keys().all(|p| !now.contains_key(p)),
    };
    if !verified {
        return Err(Fault("Pacman's exit did not match the requested package state. Run scan; do not assume this change completed.".into()));
    }
    Ok(())
}

fn query(args: &[&str]) -> Result<String, Fault> {
    let mut command = crate::native::query(PACMAN);
    command.args(args);
    crate::native::read(command, OUTPUT_LIMIT).map_err(|_| {
        Fault("Could not complete a local pacman check. No package absence or successful change can be inferred.".into())
    })
}

fn package_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 255
        && !s.starts_with('-')
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"@._+-".contains(&b))
}

fn parse_installed(raw: &str) -> Result<Packages, Fault> {
    let bad = || Fault("Pacman returned incomplete or malformed installed package data.".into());
    if raw.is_empty() || !raw.ends_with('\n') {
        return Err(bad());
    }
    let mut packages = Packages::new();
    for line in raw.lines() {
        let (name, version) = line.split_once(' ').ok_or_else(bad)?;
        if !package_name(name)
            || version.is_empty()
            || version.len() > 255
            || !version.bytes().all(|v| v.is_ascii_graphic())
            || packages.insert(name.into(), version.into()).is_some()
        {
            return Err(bad());
        }
    }
    Ok(packages)
}

fn parse_preview(raw: &str) -> Result<BTreeSet<String>, Fault> {
    let bad =
        || Fault("Pacman's local preview returned malformed or unexpected package data.".into());
    if !raw.is_empty() && !raw.ends_with('\n') {
        return Err(bad());
    }
    let mut packages = BTreeSet::new();
    for name in raw.lines() {
        if !package_name(name) || !packages.insert(name.into()) {
            return Err(bad());
        }
    }
    Ok(packages)
}

impl PackageIo for Pacman {
    fn installed(&self) -> Result<Packages, Fault> {
        parse_installed(&query(&["-Q"])?)
    }

    fn simulate(&self, operation: &Operation) -> Result<BTreeSet<String>, Fault> {
        parse_preview(&query(&operation.arguments(true)).map_err(|_| Fault(
            "Pacman could not preview this exact transaction locally. Check repository databases and dependencies using your normal Omarchy/package-manager workflow; nothing changed.".into()))?)
    }

    fn execute(&self, operation: &Operation) -> Result<(), Fault> {
        use io::IsTerminal;
        if !io::stdin().is_terminal() || !io::stdout().is_terminal() || !io::stderr().is_terminal()
        {
            return Err(Fault(
                "Open a terminal to review and authorize the package transaction.".into(),
            ));
        }
        let status = crate::native::clean("/usr/bin/sudo")
            .args(["--", PACMAN])
            .args(operation.arguments(false))
            .status()
            .map_err(|_| Fault("Could not open sudo/pacman.".into()))?;
        if status.success() {
            Ok(())
        } else {
            Err(Fault("Package manager failed or was cancelled.".into()))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    struct Fixture {
        installed: RefCell<Packages>,
        predicted: RefCell<BTreeSet<String>>,
        called: Cell<usize>,
        change: bool,
    }

    impl Fixture {
        fn new(names: &[&str], predicted: &[&str], change: bool) -> Self {
            Self {
                installed: RefCell::new(
                    names
                        .iter()
                        .map(|s| (s.to_string(), "1-1".into()))
                        .collect(),
                ),
                predicted: RefCell::new(predicted.iter().map(|s| s.to_string()).collect()),
                called: Cell::new(0),
                change,
            }
        }
    }

    impl PackageIo for Fixture {
        fn installed(&self) -> Result<Packages, Fault> {
            Ok(self.installed.borrow().clone())
        }
        fn simulate(&self, _: &Operation) -> Result<BTreeSet<String>, Fault> {
            Ok(self.predicted.borrow().clone())
        }
        fn execute(&self, op: &Operation) -> Result<(), Fault> {
            self.called.set(self.called.get() + 1);
            if self.change {
                let mut installed = self.installed.borrow_mut();
                for name in self.predicted.borrow().iter() {
                    match op.kind {
                        Kind::Install => {
                            installed.insert(name.clone(), "1-1".into());
                        }
                        Kind::Remove => {
                            installed.remove(name);
                        }
                    }
                }
            }
            Ok(())
        }
    }

    #[test]
    fn requires_verified_replacement_and_specific_vault_confirmation() {
        let f = Fixture::new(
            &["1password", "1password-cli"],
            &["1password", "1password-cli"],
            true,
        );
        assert!(plan(&f, Request::RetireOnePassword).is_err());
        f.installed
            .borrow_mut()
            .insert(KEEPASS.into(), "1-1".into());
        let p = plan(&f, Request::RetireOnePassword).unwrap();
        assert!(apply(&f, p.clone(), Consent::General).is_err());
        assert_eq!(f.called.get(), 0);
        apply(&f, p, Consent::VaultReady).unwrap();
        assert!(plan(&f, Request::RetireOnePassword).unwrap().empty());
        assert_eq!(f.called.get(), 1);
    }

    #[test]
    fn avoids_implicit_dependency_updates_and_removals() {
        let f = Fixture::new(&["qt6-base"], &[KEEPASS, "qt6-base"], true);
        assert!(plan(&f, Request::InstallKeePass).is_err());
        let f = Fixture::new(&["pinta", "hyprland"], &["pinta", "hyprland"], true);
        assert!(plan(&f, Request::RemoveOptional(["pinta".into()].into())).is_err());
        assert!(plan(&f, Request::RemoveOptional(["hyprland".into()].into())).is_err());
        assert_eq!(f.called.get(), 0);
    }

    #[test]
    fn install_does_not_imply_removal_and_arguments_are_conservative() {
        let f = Fixture::new(&["1password-beta"], &[KEEPASS, "new-dependency"], true);
        let p = plan(&f, Request::InstallKeePass).unwrap();
        assert_eq!(
            p.operation.as_ref().unwrap().arguments(false),
            ["-S", "--needed", "--", KEEPASS_REPO]
        );
        apply(&f, p, Consent::General).unwrap();
        assert!(f.installed.borrow().contains_key("1password-beta"));
        assert!(f.installed.borrow().contains_key(KEEPASS));
        assert!(plan(&f, Request::InstallKeePass).unwrap().empty());
    }

    #[test]
    fn stale_preview_and_false_success_are_failures() {
        let f = Fixture::new(&["localsend"], &["localsend"], false);
        let request = Request::RemoveOptional(["localsend".into()].into());
        let p = plan(&f, request.clone()).unwrap();
        f.installed
            .borrow_mut()
            .insert("localsend".into(), "2-1".into());
        assert!(apply(&f, p, Consent::General).is_err());
        assert_eq!(f.called.get(), 0);
        let p = plan(&f, request).unwrap();
        assert_eq!(
            p.operation.as_ref().unwrap().arguments(false),
            ["-R", "--", "localsend"]
        );
        assert!(apply(&f, p, Consent::General).is_err());
        assert_eq!(f.called.get(), 1);
    }

    #[test]
    fn malformed_queries_are_not_empty_installed_state() {
        for bad in [
            "",
            "foo 1-1",
            "foo 1-1\nfoo 2-1\n",
            "foo 1-1\nextra\n",
            "-s 1\n",
            "abc \x1b[0m\n",
        ] {
            assert!(parse_installed(bad).is_err());
        }
        assert_eq!(parse_installed("1password-cli 2:0.1-1\n").unwrap().len(), 1);
        assert!(parse_preview("foo\nfoo\n").is_err());
    }
}
