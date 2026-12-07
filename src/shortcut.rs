//! Reversible Passwords override for the exact reviewed Omarchy Lua templates.
use crate::hypr_config::{LOADER, Layout, matches_digest, stock_loader};
use crate::localfs::{self, Snapshot};
use crate::packages::{Fault, KEEPASS, PackageIo};
use crate::privacy_journal::Error;
use rustix::fd::OwnedFd;
use rustix::fs;
use std::ffi::OsStr;
use std::io::{self, Write};

// Official Omarchy quattro at 31e1a0c32cf1e542606b4596efaf633f9b036060.
const BINDINGS: &str = "cacd3c26faab5ac4b31ec8819675db191b0680eb28fe99f88aa40ca2dc283214";
const LEAF: &str = "bindings.lua";
const CUSTOM: Error = Error(
    "The Hyprland Lua files are customized, missing, or unsupported. Use a-la-carchy shortcut for the manual override; nothing was written.",
);
const DRIFT: Error = Error(
    "The Passwords shortcut files changed after the preview. Review again; nothing was written.",
);
const WRITE: Error = Error(
    "Could not verify the shortcut change. Inspect the personal binding file before retrying.",
);

pub(crate) const LUA: &str = r#"local alc_keyboard = require("default.hypr.keyboard")
o.rebind("SUPER + SHIFT + " .. alc_keyboard.key("SLASH"), "Passwords", { launch = "/usr/bin/keepassxc" })"#;

fn appendix() -> String {
    format!("\n-- A La Carchy: Passwords shortcut\n{LUA}\n")
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Change {
    Use,
    Restore,
}

impl Change {
    pub(crate) fn title(self) -> &'static str {
        match self {
            Self::Use => "Use KeePassXC for the Passwords shortcut",
            Self::Restore => "Restore the stock Passwords shortcut",
        }
    }
}

pub(crate) fn require_keepass(pm: &impl PackageIo) -> Result<(), Fault> {
    if pm.installed().is_ok_and(|pkgs| pkgs.contains_key(KEEPASS)) {
        Ok(())
    } else {
        Err(Fault("Install KeePassXC before changing the Passwords shortcut. Its installed package was not verified.".into()))
    }
}

pub(crate) struct Plan {
    layout: Layout,
    dir: OwnedFd,
    loader: Option<Snapshot>,
    before: Snapshot,
    after: Vec<u8>,
    change: Change,
}

impl Plan {
    pub(crate) fn inspect(change: Change) -> Result<Option<Self>, Error> {
        let layout = Layout::open().ok_or(CUSTOM)?;
        let dir = layout.dir().map_err(|_| CUSTOM)?;
        let before = layout.read(&dir, LEAF).map_err(|_| CUSTOM)?;
        let loader = if change == Change::Use {
            let loader = layout.read(&dir, LOADER).map_err(|_| CUSTOM)?;
            if !stock_loader(&loader.value)
                && crate::signal::managed_preimage(&loader.value).is_none()
            {
                return Err(CUSTOM);
            }
            Some(loader)
        } else {
            None
        };
        let managed = appendix();
        let original = before.value.strip_suffix(managed.as_bytes());
        let after = match (change, matches_digest(&before.value, BINDINGS), original) {
            (Change::Use, true, _) => [before.value.as_slice(), managed.as_bytes()].concat(),
            (Change::Restore, true, _) => return Ok(None),
            (Change::Use, false, Some(stock)) if matches_digest(stock, BINDINGS) => {
                return Ok(None);
            }
            (Change::Restore, false, Some(stock)) if matches_digest(stock, BINDINGS) => {
                stock.to_vec()
            }
            _ => return Err(CUSTOM),
        };
        Ok(Some(Self {
            layout,
            dir,
            loader,
            before,
            after,
            change,
        }))
    }

    pub(crate) fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\n{}", self.change.title())?;
        writeln!(out, "  Edit only hypr/bindings.lua under your user config.")?;
        match self.change {
            Change::Use => {
                writeln!(
                    out,
                    "  Replace the 1Password launcher on the stock key with /usr/bin/keepassxc."
                )?;
                writeln!(
                    out,
                    "  The override is reversible. It does not migrate vaults or change locking."
                )?;
            }
            Change::Restore => {
                writeln!(
                    out,
                    "  Remove only the exact managed override and restore the stock file bytes."
                )?;
                writeln!(
                    out,
                    "  Stock defaults can again point this key at the 1Password launcher."
                )?;
            }
        }
        writeln!(
            out,
            "  No compositor command is run; a running session may reload its config."
        )
    }

    pub(crate) fn apply(self, pm: &impl PackageIo) -> Result<(), crate::Failure> {
        if self.change == Change::Use {
            require_keepass(pm)?;
        }
        let dir = self.layout.visible_dir(&self.dir).map_err(|_| DRIFT)?;
        fs::flock(&dir, fs::FlockOperation::NonBlockingLockExclusive).map_err(|_| {
            Error("Another shortcut edit may be in progress. Review again; nothing was written.")
        })?;
        if self.before.still_at(&dir, OsStr::new(LEAF)) != Ok(true)
            || self
                .loader
                .as_ref()
                .is_some_and(|snapshot| snapshot.still_at(&dir, OsStr::new(LOADER)) != Ok(true))
        {
            return Err(DRIFT.into());
        }
        localfs::restore_at(&dir, OsStr::new(LEAF), &self.before, Some(&self.after))
            .map_err(|_| WRITE)?;
        let visible = self.layout.visible_dir(&dir).map_err(|_| WRITE)?;
        let actual = self.layout.read(&visible, LEAF).map_err(|_| WRITE)?;
        if actual.value != self.after
            || actual.stat.st_mode != self.before.stat.st_mode
            || actual.stat.st_gid != self.before.stat.st_gid
        {
            return Err(WRITE.into());
        }
        Ok(())
    }
}
