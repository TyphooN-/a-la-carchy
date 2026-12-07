//! Own one exact Signal-only rule, not the user's focus policy.
use crate::hypr_config::{self, LOADER, Layout};
use crate::localfs::{self, Snapshot};
use crate::{Failure, privacy_journal::Error};
use rustix::{fd::OwnedFd, fs};
use std::ffi::OsStr;
use std::io::Write;

const MANAGED: &[u8] = br#"
-- A La Carchy: Signal startup pointer
o.window("(?i)^signal(-desktop)?$", {
  name = "a-la-carchy-signal-no-activation-focus",
  focus_on_activate = false,
})
"#;
// Recognize the earlier personal workaround without taking ownership of it.
const PERSONAL: &[u8] = br#"o.window("(?i)^signal(-desktop)?$", {
  name = "local-signal-no-activation-focus",
  focus_on_activate = false,
})
"#;
const CUSTOM: Error = Error(
    "The personal hypr/hyprland.lua is customized, missing, or unsafe. This option needs the supported Omarchy Lua template. Leave existing rules in place; nothing was written.",
);
const DRIFT: Error =
    Error("The Hyprland config changed after the preview. Review again; nothing was written.");
const WRITE: Error =
    Error("Could not verify the Signal rule change. Inspect hypr/hyprland.lua before retrying.");

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Change {
    Enable,
    Restore,
}

impl Change {
    pub(crate) fn title(self) -> &'static str {
        match self {
            Self::Enable => "Prevent Signal startup pointer snap",
            Self::Restore => "Remove A La Carchy's Signal rule",
        }
    }
}

/// Only the exact managed block on a known preimage can be removed (or ignored
/// when checking whether the loader is safe for the Passwords shortcut).
pub(crate) fn managed_preimage(bytes: &[u8]) -> Option<&[u8]> {
    bytes
        .strip_suffix(MANAGED)
        .filter(|stock| hypr_config::stock_loader(stock))
}

pub(crate) struct Plan {
    layout: Layout,
    dir: OwnedFd,
    before: Snapshot,
    after: Vec<u8>,
}

pub(crate) fn preview(out: &mut impl Write, change: Change) -> Result<Option<Plan>, Failure> {
    let layout = Layout::open().ok_or(CUSTOM)?;
    let dir = layout.dir().map_err(|_| CUSTOM)?;
    let before = layout.read(&dir, LOADER).map_err(|_| CUSTOM)?;
    let stock = hypr_config::stock_loader(&before.value);
    let managed = managed_preimage(&before.value);
    let after = match (change, stock, managed) {
        (Change::Enable, true, _) => [before.value.as_slice(), MANAGED].concat(),
        (Change::Restore, _, Some(original)) => original.to_vec(),
        (Change::Enable, _, Some(_)) => {
            writeln!(out, "A La Carchy's Signal rule is already installed.")?;
            return Ok(None);
        }
        (Change::Restore, true, _) => {
            writeln!(out, "No A La Carchy Signal rule to remove.")?;
            return Ok(None);
        }
        _ if before.value.ends_with(PERSONAL) => {
            writeln!(
                out,
                "Found the text of a personal Signal rule. Leaving it unchanged."
            )?;
            return Ok(None);
        }
        _ => return Err(CUSTOM.into()),
    };
    writeln!(out, "\n{}", change.title())?;
    writeln!(out, "  Edit only hypr/hyprland.lua under your user config.")?;
    writeln!(
        out,
        "  {}",
        match change {
            Change::Enable =>
                "Disable focus on activation for the signal and signal-desktop window classes.",
            Change::Restore =>
                "Remove only the exact managed window rule and restore the original file bytes.",
        }
    )?;
    writeln!(out, "  Global cursor settings and shortcuts are unchanged.")?;
    writeln!(
        out,
        "  No compositor command is run; a running session may reload its config."
    )?;
    Ok(Some(Plan {
        layout,
        dir,
        before,
        after,
    }))
}

impl Plan {
    pub(crate) fn apply(self) -> Result<(), Error> {
        let dir = self.layout.visible_dir(&self.dir).map_err(|_| DRIFT)?;
        fs::flock(&dir, fs::FlockOperation::NonBlockingLockExclusive).map_err(|_| {
            Error("Another Hyprland edit may be in progress. Review again; nothing was written.")
        })?;
        self.layout.visible_dir(&dir).map_err(|_| DRIFT)?;
        let name = OsStr::new(LOADER);
        if self.before.still_at(&dir, name) != Ok(true) {
            return Err(DRIFT);
        }
        localfs::restore_at(&dir, name, &self.before, Some(&self.after)).map_err(|_| WRITE)?;
        let visible = self.layout.visible_dir(&dir).map_err(|_| WRITE)?;
        let actual = self.layout.read(&visible, LOADER).map_err(|_| WRITE)?;
        if actual.value != self.after
            || actual.stat.st_mode != self.before.stat.st_mode
            || actual.stat.st_gid != self.before.stat.st_gid
        {
            return Err(WRITE);
        }
        Ok(())
    }
}
