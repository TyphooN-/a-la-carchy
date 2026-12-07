//! Scoped reads of ordinary files in directories owned by the expected UID.
use rustix::fd::OwnedFd;
use rustix::fs::{self, AtFlags, FileType, Mode, OFlags, Stat};
use rustix::io::Errno;
use std::ffi::OsStr;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;
use std::path::{Component, Path};
use std::time::{SystemTime, UNIX_EPOCH};

const OPEN_DIR: OFlags = OFlags::RDONLY
    .union(OFlags::DIRECTORY)
    .union(OFlags::CLOEXEC)
    .union(OFlags::NOFOLLOW);

fn owned(fd: &OwnedFd, uid: u32) -> Result<(), Errno> {
    let stat = fs::fstat(fd)?;
    if stat.st_uid != uid || stat.st_mode & 0o022 != 0 {
        return Err(Errno::ACCESS);
    }
    Ok(())
}

pub fn open_owned_dir(path: &Path, uid: u32) -> Result<OwnedFd, Errno> {
    if !path.is_absolute() || path == Path::new("/") {
        return Err(Errno::INVAL);
    }
    let mut fd = fs::open("/", OPEN_DIR, Mode::empty())?;
    if uid == 0 {
        owned(&fd, uid)?;
    }
    for part in path.components().skip(1) {
        let Component::Normal(name) = part else {
            return Err(Errno::INVAL);
        };
        fd = fs::openat(&fd, name, OPEN_DIR, Mode::empty())?;
        let stat = fs::fstat(&fd)?;
        // A root-owned sticky ancestor can host a disposable HOME. A writable
        // unprotected ancestor or another user's directory is not trusted.
        let sticky_root = uid != 0 && stat.st_uid == 0 && stat.st_mode & 0o1000 != 0;
        if (stat.st_uid != 0 && stat.st_uid != uid) || (stat.st_mode & 0o022 != 0 && !sticky_root) {
            return Err(Errno::ACCESS);
        }
    }
    owned(&fd, uid)?;
    Ok(fd)
}

pub fn owned_below(root: &OwnedFd, relative: &Path, uid: u32) -> Result<Option<OwnedFd>, Errno> {
    walk_owned(root, relative, uid, false)
}

pub(crate) fn create_owned_below(
    root: &OwnedFd,
    relative: &Path,
    uid: u32,
) -> Result<OwnedFd, Errno> {
    walk_owned(root, relative, uid, true)?.ok_or(Errno::NOENT)
}

fn walk_owned(
    root: &OwnedFd,
    relative: &Path,
    uid: u32,
    create: bool,
) -> Result<Option<OwnedFd>, Errno> {
    if !relative
        .components()
        .all(|component| matches!(component, Component::Normal(_)))
    {
        return Err(Errno::INVAL);
    }
    let mut fd = root.try_clone().map_err(|_| Errno::IO)?;
    for part in relative.components() {
        fd = match fs::openat(&fd, part.as_os_str(), OPEN_DIR, Mode::empty()) {
            Ok(fd) => fd,
            Err(Errno::NOENT) if create => {
                let mode = Mode::RUSR | Mode::WUSR | Mode::XUSR;
                match fs::mkdirat(&fd, part.as_os_str(), mode) {
                    Ok(()) | Err(Errno::EXIST) => (),
                    Err(err) => return Err(err),
                }
                fs::fsync(&fd)?;
                fs::openat(&fd, part.as_os_str(), OPEN_DIR, Mode::empty())?
            }
            Err(Errno::NOENT) => return Ok(None),
            Err(err) => return Err(err),
        };
        owned(&fd, uid)?;
    }
    Ok(Some(fd))
}

pub fn same_inode(a: &Stat, b: &Stat) -> bool {
    a.st_ino == b.st_ino && a.st_dev == b.st_dev
}

pub fn same_content_metadata(a: &Stat, b: &Stat) -> bool {
    same_inode(a, b)
        && a.st_mode == b.st_mode
        && a.st_uid == b.st_uid
        && a.st_gid == b.st_gid
        && a.st_nlink == b.st_nlink
        && a.st_size == b.st_size
        && a.st_mtime == b.st_mtime
        && a.st_mtime_nsec == b.st_mtime_nsec
}

pub fn same_version(a: &Stat, b: &Stat) -> bool {
    same_content_metadata(a, b) && a.st_ctime == b.st_ctime && a.st_ctime_nsec == b.st_ctime_nsec
}

pub struct Snapshot<T = Vec<u8>> {
    // Keep an inspected inode alive until a caller finishes comparing it.
    pinned: OwnedFd,
    pub stat: Stat,
    pub value: T,
}

impl<T> Snapshot<T> {
    pub fn still_at(&self, dir: &OwnedFd, name: &std::ffi::OsStr) -> Result<bool, Errno> {
        Ok(same_version(&self.stat, &fs::fstat(&self.pinned)?)
            && same_version(
                &self.stat,
                &fs::statat(dir, name, AtFlags::SYMLINK_NOFOLLOW)?,
            ))
    }
}

impl Snapshot {
    /// The legacy journal holds content, not extended metadata. Do not
    /// replace or remove a managed inode that has attributes we cannot restore.
    pub(crate) fn require_plain(&self) -> Result<(), Errno> {
        let fd = reopen_read(&self.pinned, &self.stat)?;
        if self.stat.st_mode & 0o7000 != 0 || fs::flistxattr_query(&fd)? != 0 {
            return Err(Errno::ACCESS);
        }
        Ok(())
    }

    pub(crate) fn lock_empty_file(&self) -> Result<OwnedFd, Errno> {
        if self.stat.st_size != 0 || !self.value.is_empty() {
            return Err(Errno::INVAL);
        }
        let fd = reopen_read(&self.pinned, &self.stat)?;
        fs::flock(&fd, fs::FlockOperation::NonBlockingLockExclusive)?;
        Ok(fd)
    }
}

pub(crate) enum Replace {
    Unverified,
    TemporaryRemains,
}

/// Restore one existing, descriptor-pinned file. The caller holds the shared
/// operation lock and revalidates the directory against the current layout.
/// The final check is not atomic with rename/unlink for same-UID writers.
pub(crate) fn restore_at(
    dir: &OwnedFd,
    name: &OsStr,
    expected: &Snapshot,
    original: Option<&[u8]>,
) -> Result<(), Replace> {
    if let Some(bytes) = original {
        return publish_at(dir, name, expected.stat.st_uid, Some(expected), bytes);
    }
    require_snapshot(dir, name, expected).map_err(|_| Replace::Unverified)?;
    fs::unlinkat(dir, name, AtFlags::empty())
        .and_then(|()| fs::fsync(dir))
        .map_err(|_| Replace::Unverified)
}

fn require_snapshot(dir: &OwnedFd, name: &OsStr, expected: &Snapshot) -> Result<(), Errno> {
    expected.require_plain()?;
    if !expected.still_at(dir, name)? {
        return Err(Errno::STALE);
    }
    Ok(())
}

/// Publish only to a vacant name. Failure can leave either a temporary file
/// or a complete but not yet verified journal, never a partial journal name.
pub(crate) fn publish_new_at(
    dir: &OwnedFd,
    name: &OsStr,
    uid: u32,
    bytes: &[u8],
) -> Result<(), Replace> {
    publish_at(dir, name, uid, None, bytes)
}

fn publish_at(
    dir: &OwnedFd,
    name: &OsStr,
    uid: u32,
    expected: Option<&Snapshot>,
    bytes: &[u8],
) -> Result<(), Replace> {
    let require_current = || {
        if let Some(expected) = expected {
            require_snapshot(dir, name, expected)?;
        }
        Ok(())
    };
    require_current().map_err(|_| Replace::Unverified)?;

    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Replace::Unverified)?
        .as_nanos();
    let tmp = format!(".alacarchy-{}-{nonce:x}", std::process::id());
    let flags = OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    let mut file = File::from(
        fs::openat(dir, tmp.as_str(), flags, Mode::RUSR | Mode::WUSR)
            .map_err(|_| Replace::Unverified)?,
    );
    let staged = (|| -> Result<(), Errno> {
        file.write_all(bytes).map_err(|_| Errno::IO)?;
        let mode = expected.map_or(Mode::RUSR | Mode::WUSR, |s| {
            Mode::from_raw_mode(s.stat.st_mode)
        });
        fs::fchmod(&file, mode)?;
        let metadata = fs::fstat(&file)?;
        if metadata.st_uid != uid
            || metadata.st_mode & 0o7777 != mode.as_raw_mode()
            || expected.is_some_and(|s| {
                metadata.st_gid != s.stat.st_gid || metadata.st_mode != s.stat.st_mode
            })
            || metadata.st_nlink != 1
            || fs::flistxattr_query(&file)? != 0
        {
            return Err(Errno::ACCESS);
        }
        fs::fsync(&file)?;
        require_current()?;
        if !same_version(
            &metadata,
            &fs::statat(dir, tmp.as_str(), AtFlags::SYMLINK_NOFOLLOW)?,
        ) {
            return Err(Errno::STALE);
        }
        if expected.is_some() {
            fs::renameat(dir, tmp.as_str(), dir, name)
        } else {
            fs::renameat_with(dir, tmp.as_str(), dir, name, fs::RenameFlags::NOREPLACE)
        }
    })();
    if staged.is_err() {
        // Never remove a newer or otherwise unidentifiable temporary pathname.
        let cleaned = fs::fstat(&file).is_ok_and(|ours| {
            fs::statat(dir, tmp.as_str(), AtFlags::SYMLINK_NOFOLLOW)
                .is_ok_and(|now| same_inode(&ours, &now))
                && fs::unlinkat(dir, tmp.as_str(), AtFlags::empty()).is_ok()
                && fs::fsync(dir).is_ok()
        });
        return Err(if cleaned {
            Replace::Unverified
        } else {
            Replace::TemporaryRemains
        });
    }
    fs::fsync(dir).map_err(|_| Replace::Unverified)
}

fn reopen_read(pinned: &OwnedFd, stat: &Stat) -> Result<OwnedFd, Errno> {
    let read_fd = fs::open(
        format!("/proc/self/fd/{}", pinned.as_raw_fd()),
        OFlags::RDONLY | OFlags::CLOEXEC,
        Mode::empty(),
    )?;
    if !same_version(stat, &fs::fstat(&read_fd)?) {
        return Err(Errno::STALE);
    }
    Ok(read_fd)
}

pub enum Entry<T = Vec<u8>> {
    Missing,
    Unsupported,
    File(Snapshot<T>),
}

pub fn read_at(
    dir: &OwnedFd,
    name: &std::ffi::OsStr,
    uid: u32,
    limit: usize,
) -> Result<Entry, Errno> {
    inspect_at(dir, name, uid, limit, |reader, _| {
        let mut bytes = Vec::new();
        reader.read_to_end(&mut bytes)?;
        Ok(bytes)
    })
}

pub fn inspect_at<T>(
    dir: &OwnedFd,
    name: &std::ffi::OsStr,
    uid: u32,
    limit: usize,
    inspect: impl FnOnce(&mut dyn Read, &Stat) -> io::Result<T>,
) -> Result<Entry<T>, Errno> {
    let (pinned, stat) = match pin_at(dir, name, uid, limit)? {
        Entry::Missing => return Ok(Entry::Missing),
        Entry::Unsupported => return Ok(Entry::Unsupported),
        Entry::File(file) => (file.pinned, file.stat),
    };
    let read_fd = reopen_read(&pinned, &stat)?;
    // Allow one EOF probe at the originally observed length, rather than
    // reading up to the whole ceiling when a regular file grows underneath us.
    let mut reader = File::from(read_fd).take(stat.st_size as u64 + 1);
    let value = inspect(&mut reader, &stat).map_err(|_| Errno::IO)?;
    let snapshot = Snapshot {
        pinned,
        stat,
        value,
    };
    if reader.limit() != 1 || !snapshot.still_at(dir, name)? {
        return Err(Errno::STALE);
    }
    Ok(Entry::File(snapshot))
}

/// Pin a single owned regular file, without opening its contents for I/O.
pub(crate) fn pin_at(
    dir: &OwnedFd,
    name: &OsStr,
    uid: u32,
    limit: usize,
) -> Result<Entry<()>, Errno> {
    if !matches!((Path::new(name).components().next(), Path::new(name).file_name()),
        (Some(Component::Normal(first)), Some(leaf)) if first == name && leaf == name)
    {
        return Err(Errno::INVAL);
    }
    // O_PATH pins metadata without opening an untrusted device or FIFO for I/O.
    let pinned = match fs::openat(
        dir,
        name,
        OFlags::PATH | OFlags::NOFOLLOW | OFlags::CLOEXEC,
        Mode::empty(),
    ) {
        Ok(fd) => fd,
        Err(Errno::NOENT) => return Ok(Entry::Missing),
        Err(err) => return Err(err),
    };
    let stat = fs::fstat(&pinned)?;
    if !FileType::from_raw_mode(stat.st_mode).is_file()
        || stat.st_uid != uid
        || stat.st_mode & 0o022 != 0
        || stat.st_nlink != 1
        || !usize::try_from(stat.st_size).is_ok_and(|size| size <= limit)
    {
        return Ok(Entry::Unsupported);
    }
    Ok(Entry::File(Snapshot {
        pinned,
        stat,
        value: (),
    }))
}
