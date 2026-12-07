//! Read fixed legacy privacy journals in their original HOME/XDG scope.
use crate::json_object::{self, Object};
use crate::localfs::{self, Entry, Snapshot};
use rustix::fs::{self, AtFlags, Mode, OFlags};
use rustix::{fd::OwnedFd, io::Errno};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Deserializer, Serialize};
use std::env;
use std::ffi::OsStr;
use std::fmt;
use std::path::{Path, PathBuf};

const JOURNAL_LIMIT: usize = 1024 * 1024;
type LoadedJournal<I, R> = (Snapshot, Journal<I, R>);
const PRIVACY_DIR: &str = "a-la-carchy/privacy";
const LOCK_NAME: &str = "operation.lock";
const LOCK_ERROR: Error = Error(
    "Cannot hold the legacy privacy operation lock. Close other configurator actions and review the journal. Nothing changed.",
);
const CLEANUP_ERROR: Error = Error(
    "The setting was verified, but journal cleanup could not be confirmed. Review before retrying.",
);

#[derive(Clone, Copy, Debug)]
pub(crate) struct Error(pub(crate) &'static str);

impl fmt::Display for Error {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        out.write_str(self.0)
    }
}

#[derive(Deserialize, Serialize, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Context {
    home: PathBuf,
    #[serde(deserialize_with = "json_object::fields")]
    roots: Roots,
}

#[derive(Deserialize, Serialize, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Roots {
    cache: PathBuf,
    config: PathBuf,
    data: PathBuf,
    state: PathBuf,
}

pub(crate) struct Scope {
    layout: Context,
    fd: OwnedFd,
    pub(crate) uid: u32,
}

impl Scope {
    pub(crate) fn open() -> Result<Self, Error> {
        let bad =
            || Error("Cannot safely open HOME or the selected XDG directories. Nothing changed.");
        let uid = crate::audit::desktop_uid().ok_or_else(bad)?;
        let home = env::var_os("HOME").map(PathBuf::from).ok_or_else(bad)?;
        let fd = localfs::open_owned_dir(&home, uid).map_err(|_| bad())?;
        let root = |key: &str, default: &str| {
            let custom = env::var_os(key).map(PathBuf::from);
            crate::audit::xdg_at(&home, custom.as_deref(), default)
                .and_then(|path| path.strip_prefix(&home).ok().map(Path::to_path_buf))
                .ok_or_else(bad)
        };
        let roots = Roots {
            cache: root("XDG_CACHE_HOME", ".cache")?,
            config: root("XDG_CONFIG_HOME", ".config")?,
            data: root("XDG_DATA_HOME", ".local/share")?,
            state: root("XDG_STATE_HOME", ".local/state")?,
        };
        Ok(Self {
            layout: Context { home, roots },
            fd,
            uid,
        })
    }

    pub(crate) fn home(&self) -> &Path {
        &self.layout.home
    }

    pub(crate) fn config_root(&self) -> &Path {
        &self.layout.roots.config
    }

    pub(crate) fn config_dir(&self, suffix: &str) -> Result<Option<OwnedFd>, Errno> {
        localfs::owned_below(&self.fd, &self.config_root().join(suffix), self.uid)
    }

    pub(crate) fn owned_dir(&self, relative: &Path) -> Result<Option<OwnedFd>, Errno> {
        localfs::owned_below(&self.fd, relative, self.uid)
    }

    pub(crate) fn snapshot(
        &self,
        relative: &Path,
        limit: usize,
    ) -> Result<Option<Snapshot>, Errno> {
        let parent = relative.parent().ok_or(Errno::INVAL)?;
        let leaf = relative.file_name().ok_or(Errno::INVAL)?;
        let Some(dir) = localfs::owned_below(&self.fd, parent, self.uid)? else {
            return Ok(None);
        };
        match localfs::read_at(&dir, leaf, self.uid, limit)? {
            Entry::Missing => Ok(None),
            Entry::File(file) => Ok(Some(file)),
            Entry::Unsupported => Err(Errno::ACCESS),
        }
    }

    pub(crate) fn load_journal<I: DeserializeOwned, R: DeserializeOwned>(
        &self,
        name: &str,
        bad: Error,
    ) -> Result<Option<LoadedJournal<I, R>>, Error> {
        let Some(file) = self
            .snapshot(&self.layout.roots.state.join(name), JOURNAL_LIMIT)
            .map_err(|_| bad)?
        else {
            return Ok(None);
        };
        let journal: Journal<I, R> = json_object::decode(&file.value).map_err(|_| bad)?;
        if journal.version != 1 || journal.context != self.layout {
            return Err(bad);
        }
        Ok(Some((file, journal)))
    }

    pub(crate) fn require_same_journal(
        &self,
        name: &str,
        file: &Snapshot,
        bad: Error,
    ) -> Result<(), Error> {
        let current = self
            .snapshot(&self.layout.roots.state.join(name), JOURNAL_LIMIT)
            .map_err(|_| bad)?
            .ok_or(bad)?;
        if !localfs::same_version(&file.stat, &current.stat) || file.value != current.value {
            return Err(bad);
        }
        Ok(())
    }

    pub(crate) fn require_no_journal(&self, relative: &str, bad: Error) -> Result<(), Error> {
        let path = self.layout.roots.state.join(relative);
        if self
            .snapshot(&path, JOURNAL_LIMIT)
            .map_err(|_| bad)?
            .is_some()
        {
            return Err(bad);
        }
        Ok(())
    }

    pub(crate) fn encode_journal(
        &self,
        phase: Phase,
        items: &serde_json::Value,
        bad: Error,
    ) -> Result<Vec<u8>, Error> {
        let mut bytes = serde_json::to_vec(&serde_json::json!({
            "version": 1,
            "phase": phase.label(),
            "context": serde_json::to_value(&self.layout).map_err(|_| bad)?,
            "items": items,
        }))
        .map_err(|_| bad)?;
        bytes.push(b'\n');
        (bytes.len() <= JOURNAL_LIMIT).then_some(bytes).ok_or(bad)
    }

    pub(crate) fn begin_privacy(&self) -> Result<OperationLock, Error> {
        let dir = localfs::create_owned_below(
            &self.fd,
            &self.layout.roots.state.join(PRIVACY_DIR),
            self.uid,
        )
        .map_err(|_| LOCK_ERROR)?;
        let flags =
            OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
        let mode = Mode::RUSR | Mode::WUSR;
        match fs::openat(&dir, LOCK_NAME, flags, mode) {
            Ok(fd) => {
                fs::fchmod(&fd, mode).map_err(|_| LOCK_ERROR)?;
                fs::fsync(&fd).map_err(|_| LOCK_ERROR)?;
            }
            Err(Errno::EXIST) => (),
            Err(_) => return Err(LOCK_ERROR),
        }
        fs::fsync(&dir).map_err(|_| LOCK_ERROR)?;
        self.lock_privacy()
    }

    pub(crate) fn save_journal(
        &self,
        lock: &OperationLock,
        relative: &str,
        original: Option<&Snapshot>,
        bytes: &[u8],
        bad: Error,
    ) -> Result<Snapshot, Error> {
        let leaf = journal_leaf(relative).ok_or(bad)?;
        if bytes.len() > JOURNAL_LIMIT {
            return Err(bad);
        }
        let dir = self.privacy_dir(bad)?;
        if !lock.still_at(&dir).map_err(|_| bad)? {
            return Err(bad);
        }
        if let Some(file) = original {
            localfs::restore_at(&dir, leaf, file, Some(bytes)).map_err(|_| bad)?;
        } else {
            localfs::publish_new_at(&dir, leaf, self.uid, bytes).map_err(|_| bad)?;
        }
        let Entry::File(file) =
            localfs::read_at(&dir, leaf, self.uid, JOURNAL_LIMIT).map_err(|_| bad)?
        else {
            return Err(bad);
        };
        if file.value != bytes || file.stat.st_mode & 0o7777 != 0o600 {
            return Err(bad);
        }
        lock.require_current(self).map_err(|_| bad)?;
        self.require_same_journal(relative, &file, bad)?;
        Ok(file)
    }

    fn privacy_dir(&self, bad: Error) -> Result<OwnedFd, Error> {
        localfs::owned_below(
            &self.fd,
            &self.layout.roots.state.join(PRIVACY_DIR),
            self.uid,
        )
        .map_err(|_| bad)?
        .ok_or(bad)
    }

    pub(crate) fn lock_privacy(&self) -> Result<OperationLock, Error> {
        let dir = self.privacy_dir(LOCK_ERROR)?;
        // A valid legacy operation created this exact lock before publishing
        // its journal. A restore never creates a lock at an unexpected path.
        let Entry::File(snapshot) =
            localfs::read_at(&dir, OsStr::new(LOCK_NAME), self.uid, 0).map_err(|_| LOCK_ERROR)?
        else {
            return Err(LOCK_ERROR);
        };
        let held = snapshot.lock_empty_file().map_err(|_| LOCK_ERROR)?;
        let lock = OperationLock {
            snapshot,
            _held: held,
        };
        lock.require_current(self)?;
        Ok(lock)
    }

    pub(crate) fn retire_journal(
        &self,
        lock: &OperationLock,
        relative: &str,
        expected: &Snapshot,
    ) -> Result<(), Error> {
        let bad = CLEANUP_ERROR;
        let leaf = journal_leaf(relative).ok_or(bad)?;
        let dir = self.privacy_dir(bad)?;
        let Entry::File(now) =
            localfs::read_at(&dir, leaf, self.uid, JOURNAL_LIMIT).map_err(|_| bad)?
        else {
            return Err(bad);
        };
        if now.value != expected.value
            || !localfs::same_version(&now.stat, &expected.stat)
            || !expected.still_at(&dir, leaf).map_err(|_| bad)?
            || !lock.still_at(&dir).map_err(|_| bad)?
        {
            return Err(bad);
        }
        // Same operation lock as the legacy writer. This is not an atomic
        // compare-and-delete against unrelated processes of the same UID.
        fs::unlinkat(&dir, leaf, AtFlags::empty()).map_err(|_| bad)?;
        fs::fsync(&dir).map_err(|_| bad)?;
        let dir = self.privacy_dir(bad)?;
        if !lock.still_at(&dir).map_err(|_| bad)?
            || !matches!(
                fs::statat(&dir, leaf, AtFlags::SYMLINK_NOFOLLOW),
                Err(Errno::NOENT)
            )
        {
            return Err(bad);
        }
        Ok(())
    }
}

fn journal_leaf(relative: &str) -> Option<&OsStr> {
    let name = Path::new(relative).strip_prefix(PRIVACY_DIR).ok()?;
    name.file_name().filter(|leaf| Path::new(leaf) == name)
}

pub(crate) struct OperationLock {
    snapshot: Snapshot,
    _held: OwnedFd,
}

impl OperationLock {
    fn still_at(&self, dir: &OwnedFd) -> Result<bool, Errno> {
        self.snapshot.still_at(dir, OsStr::new(LOCK_NAME))
    }

    pub(crate) fn require_current(&self, scope: &Scope) -> Result<(), Error> {
        if !self
            .still_at(&scope.privacy_dir(LOCK_ERROR)?)
            .map_err(|_| LOCK_ERROR)?
        {
            return Err(LOCK_ERROR);
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Record<T> {
    pub(crate) id: String,
    pub(crate) original: T,
    pub(crate) target: T,
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Phase {
    Prepared,
    Changing,
    Applied,
    Failed,
}

impl Phase {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Prepared => "prepared",
            Self::Changing => "changing",
            Self::Applied => "applied",
            Self::Failed => "failed",
        }
    }
}

// Unlike indexing, GTK/GSettings journals cannot contain a resume record.
#[derive(Deserialize)]
pub(crate) enum NoResume {}

fn named_resume<'de, D, T>(deserializer: D) -> Result<Option<Object<T>>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    // The field may be absent, but an explicit null or array is not valid.
    Object::deserialize(deserializer).map(Some)
}

#[derive(Deserialize)]
#[serde(
    deny_unknown_fields,
    bound(deserialize = "I: Deserialize<'de>, R: Deserialize<'de>")
)]
pub(crate) struct Journal<I, R> {
    #[serde(deserialize_with = "json_object::fields")]
    context: Context,
    version: u8,
    #[serde(deserialize_with = "json_object::string")]
    pub(crate) phase: Phase,
    pub(crate) items: I,
    #[serde(default, deserialize_with = "named_resume")]
    pub(crate) resume: Option<Object<R>>,
}
