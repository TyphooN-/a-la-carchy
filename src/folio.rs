//! Check the protected legacy Folio package contract without launching it.
use crate::json_object;
use crate::localfs::{self, Entry, Snapshot};
use crate::recents::{GNOME, RECENT};
use rustix::fd::OwnedFd;
use rustix::fs::{self, Stat};
use rustix::io::Errno;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::ffi::OsStr;
use std::fmt;
use std::io::{self, Read, Write};
use std::path::Path;

const USR: &str = "/usr";
const DESKTOP: &str = "folio.desktop";
const BAD_MANIFEST: Error = Error("Missing, invalid or untrusted Folio capability manifest.");
const BAD_DESKTOP: Error = Error("Missing, untrusted or unsupported system Folio launcher.");
const BAD_BINARY: Error = Error("The system Folio executable could not be verified safely.");
const MISMATCH: Error = Error("Folio package bytes do not match the capability manifest.");
const CHANGED: Error =
    Error("Folio package files changed or could not be rechecked. Try again after updates finish.");

#[derive(Clone, Copy, Debug)]
pub struct Error(&'static str);

impl fmt::Display for Error {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(out, "{} Folio Recents support is unverified.", self.0)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest<'a> {
    version: u8,
    policy: &'a str,
    binary_sha256: &'a str,
    desktop_sha256: &'a str,
}

impl<'a> Manifest<'a> {
    fn checked(bytes: &'a [u8]) -> Result<Self, Error> {
        let value: Self = json_object::decode(bytes).map_err(|_| BAD_MANIFEST)?;
        let digest = |s: &str| {
            s.len() == 64
                && s.bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        };
        if value.version != 1
            || value.policy.split_once('/') != Some((GNOME, RECENT))
            || !digest(value.binary_sha256)
            || !digest(value.desktop_sha256)
        {
            return Err(BAD_MANIFEST);
        }
        Ok(value)
    }
}

fn no_override() -> Result<(), Error> {
    if !crate::audit::uses_default_data_dirs() {
        return Err(Error(
            "Custom XDG_DATA_DIRS is outside the checked launcher search order.",
        ));
    }
    let data = crate::audit::data_home()
        .ok_or(Error("Cannot check the user launcher path within HOME."))?;
    if !crate::audit::no_launcher_at(&data.join("applications").join(DESKTOP))
        || !crate::audit::no_launcher_at(&Path::new("/usr/local/share/applications").join(DESKTOP))
    {
        return Err(Error(
            "Found a Folio launcher override or could not check for one safely.",
        ));
    }
    Ok(())
}

struct Member<T> {
    parent: &'static Path,
    name: &'static OsStr,
    dir: OwnedFd,
    image: Snapshot<T>,
}

impl<T> Member<T> {
    fn read(
        usr: &OwnedFd,
        parent: &'static str,
        name: &'static str,
        error: Error,
        read: impl FnOnce(&OwnedFd, &OsStr) -> Result<Entry<T>, Errno>,
    ) -> Result<Self, Error> {
        let parent = Path::new(parent);
        let name = OsStr::new(name);
        let dir = localfs::owned_below(usr, parent, 0)
            .map_err(|_| error)?
            .ok_or(error)?;
        let Entry::File(image) = read(&dir, name).map_err(|_| error)? else {
            return Err(error);
        };
        Ok(Self {
            parent,
            name,
            dir,
            image,
        })
    }

    fn stable(&self, usr: &OwnedFd) -> Result<bool, Errno> {
        let Some(now) = localfs::owned_below(usr, self.parent, 0)? else {
            return Ok(false);
        };
        Ok(
            localfs::same_inode(&fs::fstat(&self.dir)?, &fs::fstat(&now)?)
                && self.image.still_at(&now, self.name)?,
        )
    }
}

fn elf_digest(reader: &mut dyn Read, stat: &Stat) -> io::Result<String> {
    let mut magic = [0; 4];
    if stat.st_mode & 0o111 == 0 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    reader.read_exact(&mut magic)?;
    if magic != *b"\x7fELF" {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut hash = Sha256::new();
    hash.update(magic);
    let mut buf = [0; 16_384];
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hash.update(&buf[..n]);
    }
    Ok(format!("{:x}", hash.finalize()))
}

pub fn check() -> Result<(), Error> {
    no_override()?;
    let open = || localfs::open_owned_dir(Path::new(USR), 0);
    let usr = open().map_err(|_| BAD_MANIFEST)?;
    let manifest = Member::read(
        &usr,
        "share/folio",
        "alacarchy-privacy.json",
        BAD_MANIFEST,
        |fd, name| localfs::read_at(fd, name, 0, 8192),
    )?;
    let expected = Manifest::checked(&manifest.image.value)?;
    let desktop = Member::read(
        &usr,
        "share/applications",
        DESKTOP,
        BAD_DESKTOP,
        |fd, name| localfs::read_at(fd, name, 0, 65_536),
    )?;
    if format!("{:x}", Sha256::digest(&desktop.image.value)) != expected.desktop_sha256 {
        return Err(MISMATCH);
    }
    if crate::desktop_entry::nonterminal_exec(&desktop.image.value) != Some("/usr/bin/folio %U") {
        return Err(BAD_DESKTOP);
    }
    let binary = Member::read(&usr, "bin", "folio", BAD_BINARY, |fd, name| {
        localfs::inspect_at(fd, name, 0, 64 * 1024 * 1024, elf_digest)
    })?;
    if binary.image.value != expected.binary_sha256 {
        return Err(MISMATCH);
    }
    // Re-open all fixed paths after hashing; this is an observation, not a
    // lock against a package update or a future change of launcher selection.
    let still_bound = || -> Result<bool, Errno> {
        let fresh = open()?;
        Ok(localfs::same_inode(&fs::fstat(&usr)?, &fs::fstat(&fresh)?)
            && manifest.stable(&fresh)?
            && desktop.stable(&fresh)?
            && binary.stable(&fresh)?)
    };
    if !still_bound().map_err(|_| CHANGED)? {
        return Err(CHANGED);
    }
    no_override()
}

pub fn show(out: &mut impl Write) -> io::Result<()> {
    writeln!(
        out,
        "Folio Recents capability verified for the system folio.desktop."
    )?;
    writeln!(
        out,
        "  The launcher and executable match the root-owned privacy manifest."
    )?;
    writeln!(
        out,
        "  The default file manager and active recording policy were not checked."
    )?;
    writeln!(out, "  No app was launched and no history was opened.")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_requires_exact_version_policy_and_two_lowercase_digests() {
        let policy = format!("{GNOME}/{RECENT}");
        let hash = "a".repeat(64);
        let valid = format!(
            r#"{{"version":1,"policy":"{policy}","binary_sha256":"{hash}","desktop_sha256":"{hash}"}}"#
        );
        assert!(Manifest::checked(valid.as_bytes()).is_ok());
        for invalid in [
            format!(r#"[1,"{policy}","{hash}","{hash}"]"#),
            valid.replace("\"version\":1", "\"version\":true"),
            valid.replace("\"version\":1", "\"version\":1,\"version\":1"),
            valid.replace("\"version\":1", "\"version\":1,\"extra\":null"),
            valid.replace(&policy, "different"),
            valid.replace(&hash, &"A".repeat(64)),
            valid.replace(&hash, &"a".repeat(63)),
            format!("{valid} trailing"),
        ] {
            assert!(Manifest::checked(invalid.as_bytes()).is_err());
        }
    }
}
