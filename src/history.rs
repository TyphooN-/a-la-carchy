//! Explicit, metadata-only preview and deletion of known local history files.
use crate::localfs::{self, Entry};
use crate::privacy_journal::{Error, Scope};
use rustix::fs::{self, AtFlags, Dir, Stat};
use rustix::io::Errno;
use std::env;
use std::ffi::{OsStr, OsString};
use std::io::{self, Write};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

const RECENT: &str = "recently-used.xbel";
const BUCKETS: &[&str] = &[
    ".cache/thumbnails/normal",
    ".cache/thumbnails/large",
    ".cache/thumbnails/x-large",
    ".cache/thumbnails/xx-large",
];
const LIMIT: usize = 4096;
const UNSAFE: Error = Error("Cannot safely inspect all selected history files. Nothing removed.");
const CHANGED: Error =
    Error("History files changed after preview. Nothing removed; preview again.");
const PARTIAL: Error = Error(
    "Purge stopped: removal could not be verified for every selected file. Some files may have been removed; preview again.",
);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kind {
    Recents,
    Thumbnails,
}

impl Kind {
    fn directories(self) -> &'static [&'static str] {
        match self {
            Self::Recents => &[".local/share"],
            Self::Thumbnails => BUCKETS,
        }
    }

    fn require_standard_root(self, scope: &Scope) -> Result<(), Error> {
        let (key, relative) = match self {
            Self::Recents => ("XDG_DATA_HOME", ".local/share"),
            Self::Thumbnails => ("XDG_CACHE_HOME", ".cache"),
        };
        if env::var_os(key).is_some_and(|value| {
            !value.is_empty() && Path::new(&value) != scope.home().join(relative)
        }) {
            return Err(Error(
                "Purge supports only the standard HOME data and cache paths. Nothing removed.",
            ));
        }
        Ok(())
    }
}

struct File {
    name: OsString,
    stat: Stat,
}

struct Directory {
    path: &'static str,
    stat: Stat,
    files: Vec<File>,
}

impl Directory {
    fn same(&self, other: &Self) -> bool {
        self.path == other.path
            && localfs::same_inode(&self.stat, &other.stat)
            && self.files.len() == other.files.len()
            && self
                .files
                .iter()
                .zip(&other.files)
                .all(|(a, b)| a.name == b.name && localfs::same_version(&a.stat, &b.stat))
    }
}

fn thumbnail_name(name: &OsStr) -> bool {
    name.as_bytes().strip_suffix(b".png").is_some_and(|stem| {
        stem.len() == 32 && stem.iter().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    })
}

pub(crate) struct Plan {
    kind: Kind,
    directories: Vec<Directory>,
}

impl Plan {
    pub(crate) fn inspect(kind: Kind) -> Result<Self, Error> {
        Self::capture(kind, &Scope::open()?)
    }

    fn capture(kind: Kind, scope: &Scope) -> Result<Self, Error> {
        kind.require_standard_root(scope)?;
        let mut directories = Vec::new();
        let mut visited = 0;
        for &path in kind.directories() {
            let Some(dir) = scope.owned_dir(Path::new(path)).map_err(|_| UNSAFE)? else {
                continue;
            };
            let stat = fs::fstat(&dir).map_err(|_| UNSAFE)?;
            let mut files = Vec::new();
            let mut inspect =
                |name: &OsStr| match localfs::pin_at(&dir, name, scope.uid, usize::MAX)
                    .map_err(|_| UNSAFE)?
                {
                    Entry::File(file) if file.still_at(&dir, name).map_err(|_| UNSAFE)? => {
                        files.push(File {
                            name: name.to_owned(),
                            stat: file.stat,
                        });
                        Ok(())
                    }
                    Entry::Missing if kind == Kind::Recents => Ok(()),
                    _ => Err(UNSAFE),
                };
            match kind {
                Kind::Recents => inspect(OsStr::new(RECENT))?,
                Kind::Thumbnails => {
                    for entry in Dir::read_from(&dir).map_err(|_| UNSAFE)? {
                        let entry = entry.map_err(|_| UNSAFE)?;
                        let name = OsStr::from_bytes(entry.file_name().to_bytes());
                        if name == "." || name == ".." {
                            continue;
                        }
                        visited += 1;
                        if visited > LIMIT {
                            return Err(Error(
                                "More than 4096 thumbnail directory entries. Nothing removed.",
                            ));
                        }
                        if thumbnail_name(name) {
                            inspect(name)?;
                        }
                    }
                }
            }
            files.sort_unstable_by(|a, b| a.name.cmp(&b.name));
            directories.push(Directory { path, stat, files });
        }
        Ok(Self { kind, directories })
    }

    fn len(&self) -> usize {
        self.directories.iter().map(|dir| dir.files.len()).sum()
    }

    pub(crate) fn is_empty(&self) -> bool {
        self.directories.iter().all(|dir| dir.files.is_empty())
    }

    pub(crate) fn show(&self, out: &mut impl Write) -> io::Result<()> {
        if self.is_empty() {
            return writeln!(out, "Nothing to purge in the supported locations.");
        }
        let count = self.len();
        let name = match self.kind {
            Kind::Recents => "history file",
            Kind::Thumbnails => "thumbnail file",
        };
        let plural = if count == 1 { "" } else { "s" };
        writeln!(
            out,
            "\nPreview: permanently remove {count} local {name}{plural}."
        )?;
        match self.kind {
            Kind::Recents => writeln!(out, "  Shared GTK history: ~/.local/share/{RECENT}."),
            Kind::Thumbnails => writeln!(
                out,
                "  Standard thumbnail image sizes only; other cache files stay."
            ),
        }?;
        writeln!(
            out,
            "  This does not change recording settings or securely erase backups."
        )?;
        writeln!(
            out,
            "  Close apps that may rewrite these files. No backup is made."
        )
    }

    pub(crate) fn apply(self) -> Result<(), Error> {
        let scope = Scope::open()?;
        let lock = scope.begin_privacy()?;
        let current = Self::capture(self.kind, &scope).map_err(|_| CHANGED)?;
        if self.directories.len() != current.directories.len()
            || !self
                .directories
                .iter()
                .zip(&current.directories)
                .all(|(a, b)| a.same(b))
        {
            return Err(CHANGED);
        }
        for expected in &current.directories {
            if expected.files.is_empty() {
                continue;
            }
            let dir = scope
                .owned_dir(Path::new(expected.path))
                .map_err(|_| PARTIAL)?
                .ok_or(PARTIAL)?;
            if !localfs::same_inode(&expected.stat, &fs::fstat(&dir).map_err(|_| PARTIAL)?) {
                return Err(PARTIAL);
            }
            for file in &expected.files {
                lock.require_current(&scope).map_err(|_| PARTIAL)?;
                let Entry::File(now) = localfs::pin_at(&dir, &file.name, scope.uid, usize::MAX)
                    .map_err(|_| PARTIAL)?
                else {
                    return Err(PARTIAL);
                };
                if !localfs::same_version(&file.stat, &now.stat)
                    || !now.still_at(&dir, &file.name).map_err(|_| PARTIAL)?
                {
                    return Err(PARTIAL);
                }
                // The shared lock serializes our writers, not unrelated apps.
                // Linux does not provide compare-and-unlink for this name.
                fs::unlinkat(&dir, &file.name, AtFlags::empty()).map_err(|_| PARTIAL)?;
                if !matches!(
                    fs::statat(&dir, &file.name, AtFlags::SYMLINK_NOFOLLOW),
                    Err(Errno::NOENT)
                ) {
                    return Err(PARTIAL);
                }
            }
            fs::fsync(&dir).map_err(|_| PARTIAL)?;
        }
        lock.require_current(&scope).map_err(|_| PARTIAL)?;
        if !Self::capture(self.kind, &Scope::open().map_err(|_| PARTIAL)?)
            .map_err(|_| PARTIAL)?
            .is_empty()
        {
            return Err(PARTIAL);
        }
        Ok(())
    }
}
