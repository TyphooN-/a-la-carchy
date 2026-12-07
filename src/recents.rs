//! Plan supported GNOME, GTK and Nautilus setting changes and recover their journals.
use crate::desktop_session::DesktopSession;
use crate::json_object::{self, Object};
use crate::localfs::{self, Entry, Replace, Snapshot};
use crate::privacy_journal::{Error, NoResume, Phase, Record, Scope};
use base64::{Engine, engine::general_purpose::STANDARD};
use rustix::fd::OwnedFd;
use serde::Deserialize;
use std::collections::BTreeSet;
use std::env;
use std::ffi::OsStr;
use std::io::{self, Write};
use std::path::Path;

pub const JOURNAL: &str = "a-la-carchy/privacy/recent.json";
pub const THUMBNAILS_JOURNAL: &str = "a-la-carchy/privacy/thumbnails.json";
const GTK_DIRS: [&str; 2] = ["gtk-3.0", "gtk-4.0"];
const GTK_IDS: [&str; 2] = ["recent:gtk3", "recent:gtk4"];
const GTK_FILE: &str = "settings.ini";
const GTK_LIMIT: usize = 256 * 1024;
const MARKER: &str = "# >>> a-la-carchy privacy recent";
const KEY: &str = "gtk-recent-files-enabled";
const BLOCK: &str = "# >>> a-la-carchy privacy recent\ngtk-recent-files-enabled=false\n# <<< a-la-carchy privacy recent\n";
pub(crate) const GNOME: &str = "org.gnome.desktop.privacy";
pub(crate) const RECENT: &str = "remember-recent-files";
const DCONF: &str = "/org/gnome/desktop/privacy/remember-recent-files";
const NAUTILUS: &str = "org.gnome.nautilus.preferences";
const THUMBNAIL_KEY: &str = "show-image-thumbnails";
const THUMBNAIL_DCONF: &str = "/org/gnome/nautilus/preferences/show-image-thumbnails";
const BAD_JOURNAL: Error =
    Error("Legacy recents journal is invalid or unsupported. Keep it for review; nothing changed.");
const BAD_CONFIG: Error =
    Error("Cannot safely inspect the fixed GTK settings files. Nothing changed.");
const BAD_SETTING: Error = Error(
    "Cannot verify the GNOME recents key with the default GSettings/dconf backend. Nothing changed.",
);
const CONFLICT: Error = Error(
    "Legacy recents conflict: a current setting matches neither the saved original nor its managed value. Nothing changed.",
);
const JOURNAL_DRIFT: Error =
    Error("The legacy recents journal changed after the preview. Nothing changed by Restore.");
const GTK_DRIFT: Error =
    Error("A GTK settings.ini changed after the preview. Nothing changed by Restore.");
const GNOME_DRIFT: Error =
    Error("The GNOME recents setting changed after the preview. Nothing changed by Restore.");
const GNOME_UNVERIFIED: Error = Error(
    "The GNOME recents write or readback could not be verified. GTK files were not touched and the journal was kept. Review before retrying.",
);
const GTK_UNVERIFIED: Error = Error(
    "GNOME was verified, but a GTK settings.ini could not be restored and read back. The journal was kept; restored targets are skipped on retry.",
);
const GTK_TEMPORARY: Error = Error(
    "GNOME was verified, but a GTK settings.ini could not be restored and a hidden .alacarchy- temporary file remains beside it. The journal was kept.",
);
const RESTORE_UNVERIFIED: Error = Error(
    "The final Restore readback could not be verified. The journal was kept. Review before retrying.",
);
const RECENTS_OWNED: Error = Error(
    "A recents journal exists or could not be safely ruled out. Use recents plan restore. Stop made no setting changes.",
);
const BAD_STOP_CONFIG: Error =
    Error("Cannot safely change or recover the GTK settings layout. Nothing changed.");
const RECENTS_STOP_DRIFT: Error =
    Error("A GNOME or GTK setting changed after the preview. Stop made no setting changes.");
const RECENTS_STOP_UNVERIFIED: Error = Error(
    "Stop did not verify every setting. Run recents plan restore to review recovery before retrying. Existing history was left alone.",
);
const RECENTS_STOP_TEMPORARY: Error = Error(
    "Stop may have left a hidden .alacarchy- temporary file beside a GTK settings.ini. Review recovery with recents plan restore.",
);
const BAD_THUMBNAIL_JOURNAL: Error = Error(
    "Legacy thumbnails journal is invalid or unsupported. Keep it for review; nothing changed.",
);
const BAD_THUMBNAIL_SETTING: Error = Error(
    "Cannot verify the Nautilus thumbnails key with the default GSettings/dconf backend. Nothing changed.",
);
const THUMBNAIL_CONFLICT: Error = Error(
    "Legacy thumbnails conflict: the current setting matches neither the saved original nor its managed value. Nothing changed.",
);
const THUMBNAIL_DRIFT: Error =
    Error("The Nautilus thumbnail setting changed after the preview. Nothing changed by Restore.");
const THUMBNAIL_RESTORE_UNVERIFIED: Error = Error(
    "Restore write or readback could not be verified. The journal was not removed. Review before retrying.",
);
const THUMBNAIL_OWNED: Error = Error(
    "A thumbnail journal exists or could not be safely ruled out. Use thumbnails plan restore. Stop made no setting changes.",
);
const THUMBNAIL_STOP_DRIFT: Error =
    Error("The thumbnail setting changed after the preview. Stop made no setting changes.");
const THUMBNAIL_STOP_UNVERIFIED: Error = Error(
    "Stop could not be verified. Inspect the saved state with thumbnails plan restore before retrying. The cache was not touched.",
);

impl Scope {
    fn query(&self, program: &str, args: &[&str], bad: Error) -> Result<String, Error> {
        let mut cmd = crate::native::query(program);
        cmd.args(args)
            .current_dir("/")
            .env("HOME", self.home())
            .env("XDG_CONFIG_HOME", self.home().join(self.config_root()));
        if let Some(path) = env::var_os("XDG_RUNTIME_DIR").filter(|v| !v.is_empty()) {
            localfs::open_owned_dir(Path::new(&path), self.uid).map_err(|_| bad)?;
            cmd.env("XDG_RUNTIME_DIR", path);
        }
        // Reads don't need, and do not inherit, the session-bus address.
        crate::native::read(cmd, 32).map_err(|_| bad)
    }

    fn setting_lines(
        &self,
        schema: &str,
        key: &str,
        dconf: &str,
        bad: Error,
    ) -> Result<(String, String), Error> {
        // Do not silently report a different backend from the user's override.
        for key in [
            "GSETTINGS_BACKEND",
            "GSETTINGS_SCHEMA_DIR",
            "DCONF_PROFILE",
            "GIO_EXTRA_MODULES",
        ] {
            if env::var_os(key).is_some_and(|value| !value.is_empty()) {
                return Err(bad);
            }
        }
        if !crate::audit::uses_default_data_dirs() {
            return Err(bad);
        }
        let get = |verb| self.query("/usr/bin/gsettings", &[verb, schema, key], bad);
        if get("writable")? != "true\n" {
            return Err(bad);
        }
        // Legacy journals distinguish an empty dconf read from an explicit
        // override. A profile default can make a missing user value look set.
        if !self
            .query("/usr/bin/dconf", &["read", "-d", dconf], bad)?
            .is_empty()
        {
            return Err(Error(
                "A system dconf default is set for this key. Review the legacy journal manually; nothing changed.",
            ));
        }
        let effective = get("get")?;
        let explicit = self.query("/usr/bin/dconf", &["read", dconf], bad)?;
        Ok((explicit, effective))
    }

    fn current_setting(&self) -> Result<Setting, Error> {
        let (raw, effective) = self.setting_lines(GNOME, RECENT, DCONF, BAD_SETTING)?;
        let effective = parse_bool_line(&effective).ok_or(BAD_SETTING)?;
        let raw = match raw.as_str() {
            "" => Raw::Unset,
            "true\n" => Raw::True,
            "false\n" => Raw::False,
            _ => return Err(BAD_SETTING),
        };
        let state = Setting { raw, effective };
        state.valid().then_some(state).ok_or(BAD_SETTING)
    }

    // Open one fixed GTK directory, if present, and inspect only settings.ini.
    fn gtk(&self, index: usize) -> Result<(Option<OwnedFd>, Option<Snapshot>), Error> {
        let Some(dir) = self.config_dir(GTK_DIRS[index]).map_err(|_| BAD_CONFIG)? else {
            return Ok((None, None));
        };
        match localfs::read_at(&dir, OsStr::new(GTK_FILE), self.uid, GTK_LIMIT) {
            Ok(Entry::Missing) => Ok((Some(dir), None)),
            Ok(Entry::File(file)) => Ok((Some(dir), Some(file))),
            Ok(Entry::Unsupported) | Err(_) => Err(BAD_CONFIG),
        }
    }

    fn current_thumbnail(&self) -> Result<Option<ThumbnailValue>, Error> {
        Ok(self.thumbnail_state()?.raw)
    }

    fn thumbnail_state(&self) -> Result<ThumbnailState, Error> {
        let bad = BAD_THUMBNAIL_SETTING;
        let (raw, effective) = self.setting_lines(NAUTILUS, THUMBNAIL_KEY, THUMBNAIL_DCONF, bad)?;
        let raw = if raw.is_empty() {
            ""
        } else {
            raw.strip_suffix('\n')
                .filter(|value| !value.is_empty())
                .ok_or(bad)?
        };
        let effective = effective.strip_suffix('\n').ok_or(bad)?;
        Ok(ThumbnailState {
            raw: ThumbnailValue::override_value(raw, effective, bad)?,
            effective: ThumbnailValue::parse(effective).ok_or(bad)?,
        })
    }
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
enum Raw {
    #[serde(rename = "")]
    Unset,
    #[serde(rename = "true")]
    True,
    #[serde(rename = "false")]
    False,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
enum Bool {
    True,
    False,
}

fn parse_bool_line(value: &str) -> Option<Bool> {
    match value {
        "true\n" => Some(Bool::True),
        "false\n" => Some(Bool::False),
        _ => None,
    }
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(
    deny_unknown_fields,
    bound(deserialize = "R: Deserialize<'de>, V: Deserialize<'de>")
)]
struct Setting<R = Raw, V = Bool> {
    #[serde(deserialize_with = "json_object::string")]
    raw: R,
    #[serde(deserialize_with = "json_object::string")]
    effective: V,
}

impl Setting {
    const MANAGED: Self = Self {
        raw: Raw::False,
        effective: Bool::False,
    };

    fn valid(self) -> bool {
        matches!(
            (self.raw, self.effective),
            (Raw::Unset, _) | (Raw::True, Bool::True) | (Raw::False, Bool::False)
        )
    }

    fn equals(self, saved: Self) -> bool {
        self.raw == saved.raw && (saved.raw == Raw::Unset || self.effective == saved.effective)
    }

    fn record(self) -> serde_json::Value {
        serde_json::json!({
            "raw": match self.raw { Raw::Unset => "", Raw::True => "true", Raw::False => "false" },
            "effective": match self.effective { Bool::True => "true", Bool::False => "false" },
        })
    }
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Gtk {
    Encoded(String),
    Absent(()),
}

impl Gtk {
    fn decode(self) -> Result<Option<Vec<u8>>, Error> {
        match self {
            Self::Absent(()) => Ok(None),
            Self::Encoded(text) => {
                let bytes = STANDARD.decode(text).map_err(|_| BAD_JOURNAL)?;
                if bytes.len() > GTK_LIMIT {
                    return Err(BAD_JOURNAL);
                }
                Ok(Some(bytes))
            }
        }
    }
}

#[derive(Deserialize)]
struct JournalItems(
    Object<Record<Object<Setting>>>,
    Object<Record<Gtk>>,
    Object<Record<Gtk>>,
);

// Recreate the old byte transform only for the unambiguous LF, INI subset.
// We never accept a saved target solely because it has the managed marker.
fn managed_gtk(original: &[u8]) -> Result<Vec<u8>, Error> {
    let text = std::str::from_utf8(original).map_err(|_| BAD_JOURNAL)?;
    if text.contains(MARKER)
        || text.chars().any(|c| {
            c.is_control() && !matches!(c, '\n' | '\t') || matches!(c, '\u{2028}' | '\u{2029}')
        })
    {
        return Err(BAD_JOURNAL);
    }
    let mut groups = BTreeSet::new();
    let mut keys = BTreeSet::new();
    let mut group = "";
    let mut inserted = false;
    let mut out = String::with_capacity(text.len() + BLOCK.len() + 16);
    for line in text.split_inclusive('\n') {
        let body = line.trim_ascii();
        if body.trim() != body {
            return Err(BAD_JOURNAL);
        }
        if !body.is_empty() && !body.starts_with(['#', ';']) {
            if line.starts_with([' ', '\t']) {
                return Err(BAD_JOURNAL);
            }
            if let Some(name) = body
                .strip_prefix('[')
                .and_then(|rest| rest.strip_suffix(']'))
            {
                if name.is_empty()
                    || name == "DEFAULT"
                    || !name
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b" _.-".contains(&c))
                    || !groups.insert(name)
                {
                    return Err(BAD_JOURNAL);
                }
                if group == "Settings" && !inserted {
                    out.push_str(BLOCK);
                    inserted = true;
                }
                group = name;
                keys.clear();
            } else {
                let (key, value) = body.split_once('=').ok_or(BAD_JOURNAL)?;
                let key = key.trim_ascii_end();
                if group.is_empty()
                    || key.is_empty()
                    || !key
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
                    || !keys.insert(key)
                {
                    return Err(BAD_JOURNAL);
                }
                if group == "Settings" && key == KEY {
                    if !["true", "false", "0", "1"]
                        .iter()
                        .any(|v| value.trim_ascii().eq_ignore_ascii_case(v))
                    {
                        return Err(BAD_JOURNAL);
                    }
                    out.push_str(BLOCK);
                    inserted = true;
                    continue;
                }
            }
        }
        out.push_str(line);
        if !line.ends_with('\n') {
            out.push('\n');
        }
    }
    if !groups.contains("Settings") {
        out.push_str("[Settings]\n");
    }
    if !inserted {
        out.push_str(BLOCK);
    }
    Ok(out.into_bytes())
}

struct GtkSnapshot {
    dir: Option<OwnedFd>,
    file: Option<Snapshot>,
}

impl GtkSnapshot {
    fn inspect(scope: &Scope, index: usize) -> Result<Self, Error> {
        let (dir, file) = scope.gtk(index)?;
        Ok(Self { dir, file })
    }

    fn bytes(&self) -> Option<&[u8]> {
        self.file.as_ref().map(|file| file.value.as_slice())
    }

    fn require_dir(
        before: Option<&OwnedFd>,
        now: Option<&OwnedFd>,
        bad: Error,
    ) -> Result<(), Error> {
        let stat = |fd: &OwnedFd| rustix::fs::fstat(fd).map_err(|_| bad);
        match (before, now) {
            (None, None) => Ok(()),
            (Some(a), Some(b)) if localfs::same_inode(&stat(a)?, &stat(b)?) => Ok(()),
            _ => Err(bad),
        }
    }

    fn require_plain(&self, bad: Error) -> Result<(), Error> {
        if let Some(file) = &self.file {
            file.require_plain().map_err(|_| bad)?;
        }
        Ok(())
    }

    fn recheck(&self, scope: &Scope, index: usize, bad: Error) -> Result<(), Error> {
        let now = Self::inspect(scope, index).map_err(|_| bad)?;
        Self::require_dir(self.dir.as_ref(), now.dir.as_ref(), bad)?;
        match (&self.file, now.file) {
            (None, None) => Ok(()),
            (Some(before), Some(now))
                if localfs::same_version(&before.stat, &now.stat) && before.value == now.value =>
            {
                Ok(())
            }
            _ => Err(bad),
        }
    }
}

struct GtkStop {
    before: GtkSnapshot,
    target: Vec<u8>,
}

impl GtkStop {
    fn inspect(scope: &Scope, index: usize) -> Result<Self, Error> {
        let before = GtkSnapshot::inspect(scope, index)?;
        before.require_plain(BAD_STOP_CONFIG)?;
        let target =
            managed_gtk(before.bytes().unwrap_or_default()).map_err(|_| BAD_STOP_CONFIG)?;
        if target.len() > GTK_LIMIT {
            return Err(BAD_STOP_CONFIG);
        }
        Ok(Self { before, target })
    }

    fn record(&self, index: usize) -> serde_json::Value {
        serde_json::json!({
            "id": GTK_IDS[index],
            "original": self.before.bytes().map(|bytes| STANDARD.encode(bytes)),
            "target": STANDARD.encode(&self.target),
        })
    }

    fn apply(
        &self,
        scope: &Scope,
        session: &DesktopSession,
        index: usize,
    ) -> Result<OwnedFd, Error> {
        let bad = RECENTS_STOP_UNVERIFIED;
        self.before.recheck(scope, index, bad)?;
        let dir = if let Some(before) = &self.before.dir {
            before.try_clone().map_err(|_| bad)?
        } else {
            session.create_config_child(scope, GTK_DIRS[index], bad)?
        };
        let name = OsStr::new(GTK_FILE);
        let result = if let Some(file) = &self.before.file {
            localfs::restore_at(&dir, name, file, Some(&self.target))
        } else {
            localfs::publish_new_at(&dir, name, scope.uid, &self.target)
        };
        result.map_err(|err| match err {
            Replace::Unverified => bad,
            Replace::TemporaryRemains => RECENTS_STOP_TEMPORARY,
        })?;
        self.verify(scope, index, &dir)?;
        Ok(dir)
    }

    fn verify(&self, scope: &Scope, index: usize, dir: &OwnedFd) -> Result<(), Error> {
        let bad = RECENTS_STOP_UNVERIFIED;
        let now = GtkSnapshot::inspect(scope, index).map_err(|_| bad)?;
        GtkSnapshot::require_dir(Some(dir), now.dir.as_ref(), bad)?;
        now.require_plain(bad)?;
        let file = now.file.ok_or(bad)?;
        let metadata_ok = match &self.before.file {
            Some(old) => {
                file.stat.st_mode == old.stat.st_mode && file.stat.st_gid == old.stat.st_gid
            }
            None => file.stat.st_mode & 0o7777 == 0o600,
        };
        if file.value != self.target || !metadata_ok {
            return Err(bad);
        }
        Ok(())
    }
}

pub(crate) struct Stop {
    original: Setting,
    gtk: [GtkStop; 2],
}

impl Stop {
    pub(crate) fn inspect() -> Result<(Self, DesktopSession), Error> {
        let scope = Scope::open()?;
        scope.require_no_journal(JOURNAL, RECENTS_OWNED)?;
        let session = DesktopSession::open(&scope)?;
        let original = scope.current_setting()?;
        let gtk = [GtkStop::inspect(&scope, 0)?, GtkStop::inspect(&scope, 1)?];
        Ok((Self { original, gtk }, session))
    }

    pub(crate) fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nStop new GNOME/GTK recent-file recording")?;
        let setting = if self.original == Setting::MANAGED {
            "already explicitly off; leave it unchanged"
        } else {
            "save the original and set recording off"
        };
        writeln!(out, "  GNOME: {setting}")?;
        for (label, gtk) in ["GTK 3", "GTK 4"].into_iter().zip(&self.gtk) {
            let detail = if gtk.before.file.is_some() {
                "save settings.ini and set recording off"
            } else {
                "create a managed settings.ini with recording off"
            };
            writeln!(out, "  {label}: {detail}")?;
        }
        writeln!(
            out,
            "  Existing history stays. This does not change Folio's own policy."
        )?;
        writeln!(
            out,
            "  Close other settings editors. Use recents restore to undo."
        )
    }

    pub(crate) fn apply(self, session: DesktopSession) -> Result<(), Error> {
        let scope = Scope::open()?;
        let preflight = || -> Result<(), Error> {
            session.require_current(&scope)?;
            scope.require_no_journal(JOURNAL, RECENTS_OWNED)?;
            for (index, gtk) in self.gtk.iter().enumerate() {
                gtk.before.recheck(&scope, index, RECENTS_STOP_DRIFT)?;
                gtk.before.require_plain(BAD_STOP_CONFIG)?;
            }
            if scope.current_setting()? != self.original {
                return Err(RECENTS_STOP_DRIFT);
            }
            Ok(())
        };
        preflight()?;
        let records = serde_json::json!([{
            "id": "recent:gsettings",
            "original": self.original.record(),
            "target": Setting::MANAGED.record(),
        }, self.gtk[0].record(0), self.gtk[1].record(1)]);
        let changing = scope.encode_journal(Phase::Changing, &records, BAD_STOP_CONFIG)?;
        let applied = scope.encode_journal(Phase::Applied, &records, BAD_STOP_CONFIG)?;
        let lock = scope.begin_privacy()?;
        preflight()?;
        let bad = RECENTS_STOP_UNVERIFIED;
        let journal = scope.save_journal(&lock, JOURNAL, None, &changing, bad)?;
        let guard = || -> Result<(), Error> {
            lock.require_current(&scope).map_err(|_| bad)?;
            session.require_current(&scope).map_err(|_| bad)?;
            scope.require_same_journal(JOURNAL, &journal, bad)
        };
        let require_setting = |expected| -> Result<(), Error> {
            if scope.current_setting().map_err(|_| bad)? == expected {
                Ok(())
            } else {
                Err(bad)
            }
        };
        guard()?;
        require_setting(self.original)?;
        if self.original != Setting::MANAGED {
            let mut cmd = session.gsettings_write(&scope);
            cmd.args(["set", GNOME, RECENT, "false"]);
            if !crate::native::read(cmd, 16).is_ok_and(|out| out.is_empty()) {
                return Err(bad);
            }
        }
        // The legacy lock coordinates this utility's writers, not other
        // processes using the account. Read back every target before Applied.
        let apply_gtk = |index: usize| {
            guard()?;
            require_setting(Setting::MANAGED)?;
            self.gtk[index].apply(&scope, &session, index)
        };
        let dirs = [apply_gtk(0)?, apply_gtk(1)?];
        for (index, (gtk, dir)) in self.gtk.iter().zip(&dirs).enumerate() {
            gtk.verify(&scope, index, dir)?;
        }
        require_setting(Setting::MANAGED)?;
        guard()?;
        scope.save_journal(&lock, JOURNAL, Some(&journal), &applied, bad)?;
        Ok(())
    }
}

#[derive(Debug, PartialEq, Eq)]
enum GtkAction {
    AlreadyOriginal,
    RestoreContents,
    RemoveManagedFile,
}

struct GtkRestore {
    before: GtkSnapshot,
    original: Option<Vec<u8>>,
    action: GtkAction,
}

impl GtkRestore {
    fn inspect(scope: &Scope, index: usize, record: Record<Gtk>, id: &str) -> Result<Self, Error> {
        if record.id != id {
            return Err(BAD_JOURNAL);
        }
        let original = record.original.decode()?;
        let target = record.target.decode()?.ok_or(BAD_JOURNAL)?;
        if target != managed_gtk(original.as_deref().unwrap_or_default())? {
            return Err(BAD_JOURNAL);
        }
        let before = GtkSnapshot::inspect(scope, index)?;
        let bytes = before.bytes();
        let action = if bytes == original.as_deref() {
            GtkAction::AlreadyOriginal
        } else if bytes != Some(target.as_slice()) {
            return Err(CONFLICT);
        } else if original.is_some() {
            GtkAction::RestoreContents
        } else {
            GtkAction::RemoveManagedFile
        };
        Ok(Self {
            before,
            original,
            action,
        })
    }

    fn recheck(&self, scope: &Scope, index: usize) -> Result<(), Error> {
        self.before.recheck(scope, index, GTK_DRIFT)?;
        if self.action != GtkAction::AlreadyOriginal {
            self.before.require_plain(BAD_CONFIG)?;
        }
        Ok(())
    }

    fn apply(&self, scope: &Scope, index: usize) -> Result<(), Error> {
        self.recheck(scope, index).map_err(|_| GTK_UNVERIFIED)?;
        if self.action == GtkAction::AlreadyOriginal {
            return Ok(());
        }
        let (Some(dir), Some(file)) = (&self.before.dir, &self.before.file) else {
            return Err(GTK_UNVERIFIED);
        };
        localfs::restore_at(dir, OsStr::new(GTK_FILE), file, self.original.as_deref()).map_err(
            |err| match err {
                Replace::Unverified => GTK_UNVERIFIED,
                Replace::TemporaryRemains => GTK_TEMPORARY,
            },
        )
    }

    fn verify(&self, scope: &Scope, index: usize) -> Result<(), Error> {
        let (dir, current) = scope.gtk(index).map_err(|_| RESTORE_UNVERIFIED)?;
        GtkSnapshot::require_dir(self.before.dir.as_ref(), dir.as_ref(), RESTORE_UNVERIFIED)?;
        if current.as_ref().map(|file| file.value.as_slice()) != self.original.as_deref() {
            return Err(RESTORE_UNVERIFIED);
        }
        if let (Some(before), Some(now)) = (&self.before.file, &current) {
            if before.stat.st_mode != now.stat.st_mode || before.stat.st_gid != now.stat.st_gid {
                return Err(RESTORE_UNVERIFIED);
            }
            if self.action == GtkAction::AlreadyOriginal {
                if !localfs::same_version(&before.stat, &now.stat) {
                    return Err(RESTORE_UNVERIFIED);
                }
            } else {
                now.require_plain().map_err(|_| RESTORE_UNVERIFIED)?;
            }
        }
        if let Some(dir) = dir {
            rustix::fs::fsync(&dir).map_err(|_| RESTORE_UNVERIFIED)?;
        }
        Ok(())
    }
}

pub struct Plan {
    phase: Phase,
    journal: Snapshot,
    original: Setting,
    current: Setting,
    gtk: [GtkRestore; 2],
}

impl Plan {
    pub fn inspect() -> Result<Option<Self>, Error> {
        let scope = Scope::open()?;
        let Some((journal, parsed)) =
            scope.load_journal::<JournalItems, NoResume>(JOURNAL, BAD_JOURNAL)?
        else {
            return Ok(None);
        };
        let JournalItems(Object(setting), Object(gtk3), Object(gtk4)) = parsed.items;
        let original = setting.original.0;
        if setting.id != "recent:gsettings"
            || !original.valid()
            || setting.target.0 != Setting::MANAGED
        {
            return Err(BAD_JOURNAL);
        }
        let gtk = [
            GtkRestore::inspect(&scope, 0, gtk3, GTK_IDS[0])?,
            GtkRestore::inspect(&scope, 1, gtk4, GTK_IDS[1])?,
        ];
        let current = scope.current_setting()?;
        if !current.equals(original) && current != Setting::MANAGED {
            return Err(CONFLICT);
        }
        scope.require_same_journal(JOURNAL, &journal, BAD_JOURNAL)?;
        Ok(Some(Self {
            phase: parsed.phase,
            journal,
            original,
            current,
            gtk,
        }))
    }

    pub fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nLegacy recents recovery — preview only")?;
        self.show_targets(out)?;
        writeln!(
            out,
            "  To restore these settings: a-la-carchy recents restore"
        )?;
        writeln!(
            out,
            "  Nothing changed. No history or file manager was opened."
        )
    }

    pub fn show_restore(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nRestore saved GNOME/GTK recents settings")?;
        self.show_targets(out)?;
        writeln!(
            out,
            "  Close other editors of these settings. History is left alone."
        )?;
        writeln!(
            out,
            "  The legacy journal is removed only after verified recovery."
        )
    }

    fn show_targets(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "  Journal phase: {}", self.phase.label())?;
        let gnome = match (!self.current.equals(self.original)).then_some(self.original.raw) {
            None => "already at its saved original",
            Some(Raw::Unset) => "return to the schema default (no user override)",
            Some(Raw::True) => "restore the explicit value on",
            Some(Raw::False) => "restore the explicit value off",
        };
        writeln!(out, "  GNOME: {gnome}")?;
        for (label, action) in ["GTK 3", "GTK 4"].into_iter().zip(&self.gtk) {
            let detail = match action.action {
                GtkAction::AlreadyOriginal => "already at its saved original",
                GtkAction::RestoreContents => "restore the original settings.ini bytes",
                GtkAction::RemoveManagedFile => {
                    "remove the managed settings.ini (originally absent)"
                }
            };
            writeln!(out, "  {label}: {detail}")?;
        }
        Ok(())
    }

    pub(crate) fn restore_session(&self) -> Result<DesktopSession, Error> {
        let scope = Scope::open()?;
        scope.require_same_journal(JOURNAL, &self.journal, JOURNAL_DRIFT)?;
        DesktopSession::open(&scope)
    }

    pub(crate) fn restore(self, session: DesktopSession) -> Result<(), Error> {
        let scope = Scope::open()?;
        let lock = scope.lock_privacy()?;
        let guard = || {
            lock.require_current(&scope)?;
            scope.require_same_journal(JOURNAL, &self.journal, JOURNAL_DRIFT)?;
            session.require_current(&scope)
        };
        guard()?;
        for (i, file) in self.gtk.iter().enumerate() {
            file.recheck(&scope, i)?;
        }
        if scope.current_setting()? != self.current {
            return Err(GNOME_DRIFT);
        }
        guard()?;
        let at_original = || {
            scope
                .current_setting()
                .is_ok_and(|now| now.equals(self.original))
        };

        if !self.current.equals(self.original) {
            let mut cmd = session.gsettings_write(&scope);
            match self.original.raw {
                Raw::Unset => cmd.args(["reset", GNOME, RECENT]),
                Raw::True => cmd.args(["set", GNOME, RECENT, "true"]),
                Raw::False => cmd.args(["set", GNOME, RECENT, "false"]),
            };
            if !crate::native::read(cmd, 16).is_ok_and(|out| out.is_empty()) {
                return Err(GNOME_UNVERIFIED);
            }
        }
        if !at_original() {
            return Err(GNOME_UNVERIFIED);
        }
        for (i, file) in self.gtk.iter().enumerate() {
            guard().map_err(|_| RESTORE_UNVERIFIED)?;
            if !at_original() {
                return Err(RESTORE_UNVERIFIED);
            }
            file.apply(&scope, i)?;
        }
        for (i, file) in self.gtk.iter().enumerate() {
            file.verify(&scope, i)?;
        }
        if !at_original() {
            return Err(RESTORE_UNVERIFIED);
        }
        guard().map_err(|_| RESTORE_UNVERIFIED)?;
        scope.retire_journal(&lock, JOURNAL, &self.journal)
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ThumbnailValue {
    Always,
    LocalOnly,
    Never,
}

impl ThumbnailValue {
    fn parse(value: &str) -> Option<Self> {
        match value {
            "'always'" => Some(Self::Always),
            "'local-only'" => Some(Self::LocalOnly),
            "'never'" => Some(Self::Never),
            _ => None,
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Always => "always",
            Self::LocalOnly => "local-only",
            Self::Never => "never",
        }
    }

    fn variant(self) -> &'static str {
        match self {
            Self::Always => "'always'",
            Self::LocalOnly => "'local-only'",
            Self::Never => "'never'",
        }
    }

    // An absent override can follow a changing schema default; an explicit
    // value must match the effective value exactly.
    fn override_value(raw: &str, effective: &str, bad: Error) -> Result<Option<Self>, Error> {
        let effective = Self::parse(effective).ok_or(bad)?;
        match raw {
            "" => Ok(None),
            value if Self::parse(value) == Some(effective) => Ok(Some(effective)),
            _ => Err(bad),
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct ThumbnailState {
    raw: Option<ThumbnailValue>,
    effective: ThumbnailValue,
}

impl ThumbnailState {
    const STOPPED: Self = Self {
        raw: Some(ThumbnailValue::Never),
        effective: ThumbnailValue::Never,
    };

    fn record(self) -> serde_json::Value {
        serde_json::json!({
            "raw": self.raw.map_or("", ThumbnailValue::variant),
            "effective": self.effective.variant(),
        })
    }
}

pub(crate) struct ThumbnailStop(ThumbnailState);

impl ThumbnailStop {
    pub(crate) fn inspect() -> Result<(Self, DesktopSession), Error> {
        let scope = Scope::open()?;
        scope.require_no_journal(THUMBNAILS_JOURNAL, THUMBNAIL_OWNED)?;
        let session = DesktopSession::open(&scope)?;
        session.require_nautilus(&scope)?;
        Ok((Self(scope.thumbnail_state()?), session))
    }

    pub(crate) fn needs_change(&self) -> bool {
        self.0.effective != ThumbnailValue::Never
    }

    pub(crate) fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nStop new Nautilus thumbnails")?;
        if !self.needs_change() {
            return writeln!(
                out,
                "  Nautilus thumbnail setting: already never; no ownership taken."
            );
        }
        writeln!(
            out,
            "  Nautilus thumbnail setting: {} -> never",
            self.0.effective.label()
        )?;
        writeln!(
            out,
            "  Save the original for Restore. Close other settings editors."
        )?;
        writeln!(
            out,
            "  Existing cache, file handler and other apps stay unchanged."
        )
    }

    pub(crate) fn apply(self, session: DesktopSession) -> Result<(), Error> {
        if !self.needs_change() {
            return Ok(());
        }
        let scope = Scope::open()?;
        let preflight = || -> Result<(), Error> {
            session.require_current(&scope)?;
            session.require_nautilus(&scope)?;
            scope.require_no_journal(THUMBNAILS_JOURNAL, THUMBNAIL_OWNED)?;
            if scope.thumbnail_state()? != self.0 {
                return Err(THUMBNAIL_STOP_DRIFT);
            }
            Ok(())
        };
        preflight()?;
        let lock = scope.begin_privacy()?;
        let bad = THUMBNAIL_STOP_UNVERIFIED;
        let records = serde_json::json!([{
            "id": "thumbnails:gsettings",
            "original": self.0.record(),
            "target": ThumbnailState::STOPPED.record(),
        }]);
        let changing = scope.encode_journal(Phase::Changing, &records, bad)?;
        let applied = scope.encode_journal(Phase::Applied, &records, bad)?;
        preflight()?;
        let journal = scope.save_journal(&lock, THUMBNAILS_JOURNAL, None, &changing, bad)?;
        let guard = || -> Result<(), Error> {
            lock.require_current(&scope).map_err(|_| bad)?;
            session.require_current(&scope).map_err(|_| bad)?;
            session.require_nautilus(&scope).map_err(|_| bad)?;
            scope.require_same_journal(THUMBNAILS_JOURNAL, &journal, bad)
        };
        guard()?;
        if scope.thumbnail_state().map_err(|_| bad)? != self.0 {
            return Err(bad);
        }
        // The journal is durable before the write. This does not serialize
        // against unrelated editors of the same key on the user's bus.
        let mut cmd = session.gsettings_write(&scope);
        cmd.args([
            "set",
            NAUTILUS,
            THUMBNAIL_KEY,
            ThumbnailValue::Never.variant(),
        ]);
        if !crate::native::read(cmd, 16).is_ok_and(|out| out.is_empty())
            || scope.thumbnail_state().map_err(|_| bad)? != ThumbnailState::STOPPED
        {
            return Err(bad);
        }
        guard()?;
        scope.save_journal(&lock, THUMBNAILS_JOURNAL, Some(&journal), &applied, bad)?;
        Ok(())
    }
}

type ThumbnailItems = [Object<Record<Object<Setting<String, String>>>>; 1];

enum ThumbnailAction {
    AlreadyOriginal,
    ResetDefault,
    Restore(ThumbnailValue),
}

pub struct ThumbnailPlan {
    journal: Snapshot,
    phase: Phase,
    original: Option<ThumbnailValue>,
    current: Option<ThumbnailValue>,
}

impl ThumbnailPlan {
    pub fn inspect() -> Result<Option<Self>, Error> {
        let scope = Scope::open()?;
        let bad = BAD_THUMBNAIL_JOURNAL;
        let Some((file, journal)) =
            scope.load_journal::<ThumbnailItems, NoResume>(THUMBNAILS_JOURNAL, bad)?
        else {
            return Ok(None);
        };
        let [Object(record)] = journal.items;
        let target = &record.target.0;
        if record.id != "thumbnails:gsettings"
            || target.raw != "'never'"
            || target.effective != "'never'"
        {
            return Err(bad);
        }
        let original = &record.original.0;
        let original = ThumbnailValue::override_value(&original.raw, &original.effective, bad)?;
        let current = scope.current_thumbnail()?;
        if current != original && current != Some(ThumbnailValue::Never) {
            return Err(THUMBNAIL_CONFLICT);
        }
        scope.require_same_journal(THUMBNAILS_JOURNAL, &file, bad)?;
        Ok(Some(Self {
            journal: file,
            phase: journal.phase,
            original,
            current,
        }))
    }

    pub fn show(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nLegacy Nautilus thumbnails recovery — preview only")?;
        self.show_action(out)?;
        writeln!(out, "  To run Restore in the standard Nautilus session:")?;
        writeln!(out, "    a-la-carchy thumbnails restore")?;
        writeln!(
            out,
            "  Nothing changed. No thumbnail cache or file manager was opened."
        )
    }

    pub fn show_restore(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "\nRestore one Nautilus setting")?;
        self.show_action(out)?;
        writeln!(
            out,
            "  Close any editor of this setting. The cache is left alone."
        )?;
        writeln!(
            out,
            "  Remove this legacy journal only after verifying the original."
        )
    }

    fn action(&self) -> ThumbnailAction {
        if self.current == self.original {
            ThumbnailAction::AlreadyOriginal
        } else if let Some(value) = self.original {
            ThumbnailAction::Restore(value)
        } else {
            ThumbnailAction::ResetDefault
        }
    }

    fn show_action(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "  Journal phase: {}", self.phase.label())?;
        write!(out, "  Nautilus thumbnail setting: ")?;
        match self.action() {
            ThumbnailAction::AlreadyOriginal => writeln!(out, "already at its saved original"),
            ThumbnailAction::ResetDefault => {
                writeln!(out, "return to the schema default (no user override)")
            }
            ThumbnailAction::Restore(value) => {
                writeln!(out, "restore the explicit value {}", value.label())
            }
        }
    }

    pub(crate) fn restore_session(&self) -> Result<DesktopSession, Error> {
        let scope = Scope::open()?;
        scope.require_same_journal(THUMBNAILS_JOURNAL, &self.journal, BAD_THUMBNAIL_JOURNAL)?;
        let session = DesktopSession::open(&scope)?;
        session.require_nautilus(&scope)?;
        Ok(session)
    }

    pub(crate) fn restore(self, session: DesktopSession) -> Result<bool, Error> {
        // Reopen after consent; don't act on an inode detached from the
        // user's current HOME or a journal replaced while waiting for input.
        let scope = Scope::open()?;
        let lock = scope.lock_privacy()?;
        let bad = BAD_THUMBNAIL_JOURNAL;
        scope.require_same_journal(THUMBNAILS_JOURNAL, &self.journal, bad)?;
        session.require_current(&scope)?;
        session.require_nautilus(&scope)?;
        if scope.current_thumbnail()? != self.current {
            return Err(THUMBNAIL_DRIFT);
        }
        lock.require_current(&scope)?;
        scope.require_same_journal(THUMBNAILS_JOURNAL, &self.journal, bad)?;
        session.require_current(&scope)?;

        let wrote = self.current != self.original;
        if wrote {
            let mut cmd = session.gsettings_write(&scope);
            match self.original {
                Some(value) => cmd.args(["set", NAUTILUS, THUMBNAIL_KEY, value.variant()]),
                None => cmd.args(["reset", NAUTILUS, THUMBNAIL_KEY]),
            };
            if !crate::native::read(cmd, 16).is_ok_and(|out| out.is_empty()) {
                return Err(THUMBNAIL_RESTORE_UNVERIFIED);
            }
        }
        if !scope
            .current_thumbnail()
            .is_ok_and(|now| now == self.original)
            || session.require_current(&scope).is_err()
            || session.require_nautilus(&scope).is_err()
        {
            return Err(THUMBNAIL_RESTORE_UNVERIFIED);
        }
        scope.retire_journal(&lock, THUMBNAILS_JOURNAL, &self.journal)?;
        Ok(wrote)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recreates_the_legacy_gtk_bytes_for_lf_configs() {
        let original = b"# comment\n[Settings]\ngtk-decoration-layout=close:\ngtk-recent-files-enabled = 1\n[Another]\nname=example";
        let expected = format!(
            "# comment\n[Settings]\ngtk-decoration-layout=close:\n{BLOCK}[Another]\nname=example\n"
        );
        assert_eq!(managed_gtk(original).unwrap(), expected.into_bytes());
        assert_eq!(
            managed_gtk(b"").unwrap(),
            format!("[Settings]\n{BLOCK}").into_bytes()
        );
    }

    #[test]
    fn refuses_layouts_outside_the_tested_transform() {
        for original in [
            "[Settings] # note\nx=42\n",
            "[Settings]\n{bad}",
            "[DEFAULT]\nhello=world\n",
            "[Settings]\ngtk-recent-files-enabled=maybe\n",
            "[Settings]\r\n",
            BLOCK,
            "[Settings]\nk=1\nk=2\n",
            "[Settings]\n[Settings]\n",
        ] {
            assert!(managed_gtk(original.as_bytes()).is_err(), "{original:?}");
        }
    }
}
