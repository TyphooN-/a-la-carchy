//! LocalSearch recovery evidence only. No systemd calls or unit-file reads.
use crate::json_object::{self, Object};
use crate::localfs;
use crate::privacy_journal::{Error, Phase, Record, Scope};
use rustix::fd::OwnedFd;
use rustix::fs::{self, AtFlags, FileType, Mode, OFlags};
use rustix::io::Errno;
use serde::Deserialize;
use std::io::{self, Write};

pub(crate) const JOURNAL: &str = "a-la-carchy/privacy/indexing.json";
// Match the legacy writer's exact ordered unit IDs, never journal-supplied paths.
const UNITS: [(&str, &str); 2] = [
    ("localsearch-3.service", "indexing:localsearch-3.service"),
    (
        "localsearch-control-3.service",
        "indexing:localsearch-control-3.service",
    ),
];
const BAD_JOURNAL: Error = Error(
    "Legacy indexing journal is invalid or unsupported. Keep it for review; nothing changed.",
);

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
enum Unit {
    Static,
    Masked,
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
enum Activity {
    Active,
    Inactive,
}

#[derive(Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct SavedState {
    #[serde(deserialize_with = "json_object::string")]
    unit: Unit,
    #[serde(deserialize_with = "json_object::string")]
    active: Activity,
}

impl SavedState {
    const MASKED: Self = Self {
        unit: Unit::Masked,
        active: Activity::Inactive,
    };
    const RUNNING: Self = Self {
        unit: Unit::Static,
        active: Activity::Active,
    };

    fn label(self) -> Option<&'static str> {
        match (self.unit, self.active) {
            (Unit::Static, Activity::Active) => Some("static, active"),
            (Unit::Static, Activity::Inactive) => Some("static, inactive"),
            (Unit::Masked, Activity::Inactive) => Some("masked, inactive"),
            (Unit::Masked, Activity::Active) => None,
        }
    }
}

type Items = [Object<Record<Object<SavedState>>>; 2];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Resume {
    id: String,
    // This is the old Home.version tuple, not permission to resume a write.
    parent: [u64; 8],
}

impl Resume {
    fn unit(&self, phase: Phase, items: &Items, uid: u32) -> Result<&'static str, Error> {
        let index = UNITS
            .iter()
            .position(|(_, id)| self.id == *id)
            .ok_or(BAD_JOURNAL)?;
        let [_, inode, _, _, _, mode, owner, links] = self.parent;
        let mode = u32::try_from(mode).map_err(|_| BAD_JOURNAL)?;
        if !matches!(phase, Phase::Changing | Phase::Failed)
            || items[index].0.original.0 != SavedState::RUNNING
            || FileType::from_raw_mode(mode) != FileType::Directory
            || mode & 0o022 != 0
            || owner != u64::from(uid)
            || inode == 0
            || links == 0
        {
            return Err(BAD_JOURNAL);
        }
        Ok(UNITS[index].0)
    }
}

#[derive(Clone, Copy)]
enum Mask {
    Exact,
    Absent,
    Different,
    Unknown,
}

impl Mask {
    fn inspect(dir: &OwnedFd, name: &str, uid: u32) -> Result<Self, Errno> {
        let pinned = match fs::openat(
            dir,
            name,
            OFlags::PATH | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        ) {
            Ok(fd) => fd,
            Err(Errno::NOENT) => return Ok(Self::Absent),
            Err(err) => return Err(err),
        };
        let st = fs::fstat(&pinned)?;
        if FileType::from_raw_mode(st.st_mode) != FileType::Symlink
            || st.st_uid != uid
            || st.st_nlink != 1
        {
            return Ok(Self::Different);
        }
        // Read only the symlink text through its pinned fd. One extra byte
        // distinguishes a longer target with the exact prefix. Never follow it.
        const DEST: &[u8] = b"/dev/null";
        let mut target = [0; DEST.len() + 1];
        let len = fs::readlinkat_raw(&pinned, "", &mut target)?;
        if !localfs::same_version(&st, &fs::fstat(&pinned)?)
            || !localfs::same_version(&st, &fs::statat(dir, name, AtFlags::SYMLINK_NOFOLLOW)?)
        {
            return Err(Errno::STALE);
        }
        Ok(if target.get(..len) == Some(DEST) {
            Self::Exact
        } else {
            Self::Different
        })
    }

    fn label(self) -> &'static str {
        match self {
            Self::Exact => "exact /dev/null link present",
            Self::Absent => "absent at the fixed path",
            Self::Different => "different entry; not a verified mask",
            Self::Unknown => "could not inspect safely",
        }
    }
}

pub(crate) struct Review {
    phase: Option<Phase>,
    originals: [Option<&'static str>; 2],
    checkpoint: Option<&'static str>,
    masks: [Mask; 2],
}

impl Review {
    pub(crate) fn inspect() -> Result<Self, Error> {
        let scope = Scope::open()?;
        let saved = scope.load_journal::<Items, Resume>(JOURNAL, BAD_JOURNAL)?;
        let mut originals = [None; 2];
        let mut checkpoint = None;
        if let Some((_, journal)) = &saved {
            for ((entry, (_, id)), label) in journal.items.iter().zip(UNITS).zip(&mut originals) {
                let entry = &entry.0;
                if entry.id != id || entry.target.0 != SavedState::MASKED {
                    return Err(BAD_JOURNAL);
                }
                *label = Some(entry.original.0.label().ok_or(BAD_JOURNAL)?);
            }
            if let Some(Object(resume)) = &journal.resume {
                checkpoint = Some(resume.unit(journal.phase, &journal.items, scope.uid)?);
            }
        }
        let masks = match scope.config_dir("systemd/user") {
            Ok(Some(dir)) => {
                UNITS.map(|(unit, _)| Mask::inspect(&dir, unit, scope.uid).unwrap_or(Mask::Unknown))
            }
            Ok(None) => [Mask::Absent; 2],
            Err(_) => [Mask::Unknown; 2],
        };
        let phase = if let Some((file, journal)) = saved {
            scope.require_same_journal(JOURNAL, &file, BAD_JOURNAL)?;
            Some(journal.phase)
        } else {
            None
        };
        Ok(Self {
            phase,
            originals,
            checkpoint,
            masks,
        })
    }

    pub(crate) fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nLegacy LocalSearch recovery — read-only")?;
        if let Some(phase) = self.phase {
            writeln!(out, "  Journal phase: {}", phase.label())?;
        } else {
            writeln!(out, "  No legacy indexing journal found.")?;
        }
        if let Some(unit) = self.checkpoint {
            let state = if matches!(self.phase, Some(Phase::Failed)) {
                "Interrupted Restore"
            } else {
                "Restore"
            };
            writeln!(out, "  {state} checkpoint recorded for {unit}.")?;
        }
        for (i, (unit, _)) in UNITS.into_iter().enumerate() {
            writeln!(out, "  {unit}")?;
            if let Some(value) = self.originals[i] {
                writeln!(out, "    Saved original: {value}")?;
            }
            writeln!(out, "    User mask: {}", self.masks[i].label())?;
        }
        writeln!(
            out,
            "  Running service state and overrides were not checked."
        )?;
        writeln!(
            out,
            "  Nothing changed. For legacy recovery, see LEGACY.md."
        )
    }
}
