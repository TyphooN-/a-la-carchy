//! Shared location and ownership checks for the bounded Omarchy Lua edits.
use crate::localfs::{self, Entry, Snapshot};
use rustix::{fd::OwnedFd, fs, io::Errno};
use sha2::{Digest, Sha256};
use std::ffi::OsStr;
use std::path::{Path, PathBuf};

pub(crate) const LOADER: &str = "hyprland.lua";
// The stock Omarchy loader is identical at the shortcut and release pins.
const LOADER_SHA256: &str = "6075f84ab2524cae386be248667033bc44f01c4128f1640ae2c2de18c9fecc2f";
const LIMIT: usize = 16 * 1024;

pub(crate) fn matches_digest(bytes: &[u8], digest: &str) -> bool {
    format!("{:x}", Sha256::digest(bytes)) == digest
}

pub(crate) fn stock_loader(bytes: &[u8]) -> bool {
    matches_digest(bytes, LOADER_SHA256)
}

pub(crate) struct Layout {
    home: PathBuf,
    relative: PathBuf,
    uid: u32,
}

impl Layout {
    pub(crate) fn open() -> Option<Self> {
        let uid = crate::audit::desktop_uid()?;
        let home = PathBuf::from(std::env::var_os("HOME")?);
        let custom = std::env::var_os("XDG_CONFIG_HOME");
        let config = crate::audit::xdg_at(&home, custom.as_deref().map(Path::new), ".config")?;
        let relative = config.strip_prefix(&home).ok()?.join("hypr");
        Some(Self {
            home,
            relative,
            uid,
        })
    }

    pub(crate) fn dir(&self) -> Result<OwnedFd, Errno> {
        let home = localfs::open_owned_dir(&self.home, self.uid)?;
        localfs::owned_below(&home, &self.relative, self.uid)?.ok_or(Errno::NOENT)
    }

    pub(crate) fn read(&self, dir: &OwnedFd, name: &str) -> Result<Snapshot, Errno> {
        let Entry::File(file) = localfs::read_at(dir, OsStr::new(name), self.uid, LIMIT)? else {
            return Err(Errno::INVAL);
        };
        file.require_plain()?;
        Ok(file)
    }

    pub(crate) fn visible_dir(&self, expected: &OwnedFd) -> Result<OwnedFd, Errno> {
        let dir = self.dir()?;
        if !localfs::same_inode(&fs::fstat(expected)?, &fs::fstat(&dir)?) {
            return Err(Errno::STALE);
        }
        Ok(dir)
    }
}
