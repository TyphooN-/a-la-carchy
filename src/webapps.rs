//! Read-only inventory of recognized Omarchy desktop launchers.
use crate::localfs;
use rustix::fd::OwnedFd;
use rustix::fs::Dir;
use rustix::io::Errno;

use std::collections::BTreeSet;
use std::env;
use std::ffi::OsStr;
use std::fmt;
use std::path::{Path, PathBuf};

const ACTIVE: &str = ".desktop";
const STASH: &str = ".desktop.alc-hidden";
const ENTRY_LIMIT: usize = 1024;
const FILE_LIMIT: usize = 16 * 1024;
pub(crate) const READ_ONLY: &str = "Launcher listing is read-only in this release.";

#[derive(Debug)]
pub struct Error(pub &'static str);

impl fmt::Display for Error {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        out.write_str(self.0)
    }
}

#[derive(Clone, Copy)]
pub enum State {
    Available,
    SetAside,
    Conflict,
}

impl State {
    pub fn label(self) -> &'static str {
        match self {
            Self::Available => "Available",
            Self::SetAside => "Set aside",
            Self::Conflict => "Conflict",
        }
    }
}

pub fn valid_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 96
        && s == s.trim()
        && !s.starts_with('.')
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b" -_.()+".contains(&c))
}

/// Recognize exactly one URL argument, preserving its on-disk representation.
fn single_url_argument(args: &str) -> Option<&str> {
    let (target, quoted) = match args.strip_prefix('"') {
        Some(inner) => (inner.strip_suffix('"')?, true),
        None => (args, false),
    };
    let mut bytes = target.as_bytes();
    while let Some((&byte, rest)) = bytes.split_first() {
        bytes = match (quoted, byte, rest) {
            // Omarchy quotes the Exec argument, then escapes it as a desktop
            // entry string. Each Exec backslash is doubled in the raw file.
            (true, b'\\', [b'\\', b'"' | b'$' | b'`', tail @ ..])
            | (true, b'\\', [b'\\', b'\\', b'\\', tail @ ..]) => tail,
            // The stock writer emits %% for a literal percent. A lone %
            // would be interpreted by the desktop-entry reader as a field code.
            (_, b'%', [b'%', tail @ ..]) => tail,
            (_, b'%', _) => return None,
            (_, b'"' | b'\\' | b'$' | b'`', _) | (false, b'\'', _) => return None,
            (_, byte, _) if byte.is_ascii_whitespace() || byte.is_ascii_control() => return None,
            _ => rest,
        };
    }
    Some(target)
}

fn supported(bytes: &[u8]) -> bool {
    let Some((program, args)) =
        crate::desktop_entry::nonterminal_exec(bytes).and_then(|s| s.split_once([' ', '\t']))
    else {
        return false;
    };
    let args = args.trim_ascii_start();
    match program {
        "omarchy-launch-webapp" => single_url_argument(args)
            .and_then(|target| target.split_once("://"))
            .is_some_and(|(scheme, rest)| {
                (scheme.eq_ignore_ascii_case("https") || scheme.eq_ignore_ascii_case("http"))
                    && rest
                        .bytes()
                        .next()
                        .is_some_and(|c| c.is_ascii_alphanumeric() || c == b'[')
            }),
        "omarchy-webapp-handler-hey" | "omarchy-webapp-handler-zoom" => args == "%u",
        _ => false,
    }
}

enum Entry {
    Missing,
    Other,
    Web(Vec<u8>),
}

pub struct Launchers {
    fd: OwnedFd,
    uid: u32,
}

impl Launchers {
    pub fn open() -> Result<Option<Self>, Error> {
        let uid =
            crate::audit::desktop_uid().ok_or(Error("Use your regular desktop user, not root."))?;
        let home = env::var_os("HOME")
            .map(PathBuf::from)
            .ok_or(Error("HOME is not set."))?;
        if !home.is_absolute() || home == Path::new("/") {
            return Err(Error("Expected an absolute user HOME."));
        }
        let data = home.join(".local/share");
        if env::var_os("XDG_DATA_HOME").is_some_and(|p| !p.is_empty() && Path::new(&p) != data) {
            return Err(Error(
                "Launcher inventory only checks the standard user applications directory.",
            ));
        }
        let root = localfs::open_owned_dir(&home, uid)
            .map_err(|_| Error("Cannot safely open HOME; check ownership and symlinks."))?;
        let dir = localfs::owned_below(&root, Path::new(".local/share/applications"), uid)
            .map_err(|error| match error {
                Errno::ACCESS => {
                    Error("The user applications directory has unsafe permissions or ownership.")
                }
                _ => Error("Cannot safely open the user applications directory."),
            })?;
        Ok(dir.map(|fd| Self { fd, uid }))
    }

    fn read(&self, name: &str) -> Result<Entry, Error> {
        match localfs::read_at(&self.fd, OsStr::new(name), self.uid, FILE_LIMIT) {
            Ok(localfs::Entry::Missing) => Ok(Entry::Missing),
            Ok(localfs::Entry::File(snapshot)) if supported(&snapshot.value) => {
                Ok(Entry::Web(snapshot.value))
            }
            Ok(_) => Ok(Entry::Other),
            Err(Errno::STALE) => Err(Error(
                "A launcher changed during inspection. Review it again.",
            )),
            Err(_) => Err(Error("A launcher could not be read safely.")),
        }
    }

    pub(crate) fn compare(&self, name: &str, digest: &str) -> &'static str {
        use sha2::{Digest, Sha256};
        let active = self.read(&format!("{name}{ACTIVE}"));
        let stash = self.read(&format!("{name}{STASH}"));
        match (active, stash) {
            (Ok(Entry::Missing), Ok(Entry::Missing)) => "Absent",
            (Ok(Entry::Web(bytes)), Ok(Entry::Missing)) => {
                if format!("{:x}", Sha256::digest(bytes)) == digest {
                    "Matches stock"
                } else {
                    "Different"
                }
            }
            (Ok(Entry::Missing), Ok(Entry::Web(_))) => "Set aside",
            (Ok(Entry::Web(_)), Ok(Entry::Web(_))) => "Conflict",
            _ => "Unknown",
        }
    }

    pub fn list(&self) -> Result<Vec<(String, State)>, Error> {
        let dir = Dir::read_from(&self.fd).map_err(|_| Error("Cannot list user launchers."))?;
        let mut names = BTreeSet::new();
        for (i, entry) in dir.enumerate() {
            if i >= ENTRY_LIMIT {
                return Err(Error(
                    "Too many launcher directory entries for a safe inventory.",
                ));
            }
            let entry = entry.map_err(|_| Error("Cannot read the full launcher directory."))?;
            if let Ok(file) = entry.file_name().to_str() {
                if let Some(name) = file
                    .strip_suffix(ACTIVE)
                    .or_else(|| file.strip_suffix(STASH))
                    .filter(|s| valid_name(s))
                {
                    names.insert(name.to_owned());
                }
            }
        }
        let mut rows = Vec::new();
        for name in names {
            let a = self.read(&format!("{name}{ACTIVE}"))?;
            let b = self.read(&format!("{name}{STASH}"))?;
            let state = match (a, b) {
                (Entry::Web(_), Entry::Missing) => State::Available,
                (Entry::Missing, Entry::Web(_)) => State::SetAside,
                (Entry::Web(_), _) | (_, Entry::Web(_)) => State::Conflict,
                _ => continue,
            };
            rows.push((name, state));
        }
        Ok(rows)
    }
}
