//! User-owned selection profiles. Loading one never authorizes changes.
use crate::localfs::{self, Entry, Snapshot};
use crate::privacy_journal::Error;
use crate::webapps;
use rustix::{fd::OwnedFd, fs};
use serde::{Deserialize, Deserializer, Serialize, de};
use std::collections::BTreeMap;
use std::env;
use std::ffi::OsStr;
use std::fmt;
use std::marker::PhantomData;
use std::path::PathBuf;

const FILE: &str = "selections.json";
const LIMIT: usize = 128 * 1024;
const MAX_LAUNCHERS: usize = 1024;
const VERSION: u8 = 1;
const BAD: Error = Error("The selections.json profile is invalid or uses an unsupported version.");
const LAUNCHERS_DEFERRED: Error = Error(
    "The profile contains deferred launcher actions. No changes made. Set their webapps values to null in selections.json before continuing.",
);
const UNSAFE: Error = Error(
    "Cannot use the selection profile safely. Check its location, ownership and permissions (0600).",
);
const DRIFT: Error =
    Error("The selection profile changed on disk. Reopen A La Carchy before saving or applying.");
const SAVE: Error = Error(
    "Could not verify saving selections.json. Review the profile before retrying. No batch actions ran.",
);

#[derive(Clone, Copy, Debug, Deserialize, Eq, Ord, PartialEq, PartialOrd, Serialize)]
#[serde(rename_all = "kebab-case")]
pub(crate) enum Id {
    InstallKeepassxc,
    RemoveOnepassword,
    RemoveLibreoffice,
    RemoveLocalsend,
    RemoveObsidian,
    RemovePinta,
    UseKeepassShortcut,
    RestorePasswordShortcut,
    StopRecents,
    RestoreRecents,
    StopThumbnails,
    RestoreThumbnails,
    PurgeRecents,
    PurgeThumbnails,
    PreventSignalPointerSnap,
    RestoreSignalPointerSnap,
}

impl Id {
    const SIGNAL: &'static [Self] = &[
        Self::PreventSignalPointerSnap,
        Self::RestoreSignalPointerSnap,
    ];
    pub(crate) const CATEGORIES: [&'static [Self]; 4] = [
        &[
            Self::InstallKeepassxc,
            Self::RemoveOnepassword,
            Self::RemoveLibreoffice,
            Self::RemoveLocalsend,
            Self::RemoveObsidian,
            Self::RemovePinta,
            Self::UseKeepassShortcut,
            Self::RestorePasswordShortcut,
        ],
        &[
            Self::StopRecents,
            Self::RestoreRecents,
            Self::StopThumbnails,
            Self::RestoreThumbnails,
        ],
        &[Self::PurgeRecents, Self::PurgeThumbnails],
        Self::SIGNAL,
    ];

    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::InstallKeepassxc => "Install KeePassXC",
            Self::RemoveOnepassword => "Remove 1Password (vault must be ready)",
            Self::RemoveLibreoffice => "Remove LibreOffice",
            Self::RemoveLocalsend => "Remove LocalSend",
            Self::RemoveObsidian => "Remove Obsidian",
            Self::RemovePinta => "Remove Pinta",
            Self::UseKeepassShortcut => crate::shortcut::Change::Use.title(),
            Self::RestorePasswordShortcut => crate::shortcut::Change::Restore.title(),
            Self::StopRecents => "Stop new GNOME/GTK recents",
            Self::RestoreRecents => "Restore saved GNOME/GTK recents settings",
            Self::StopThumbnails => "Stop new Nautilus thumbnails",
            Self::RestoreThumbnails => "Restore saved Nautilus thumbnail settings",
            Self::PurgeRecents => "Purge shared GTK recents",
            Self::PurgeThumbnails => "Purge standard thumbnail images",
            Self::PreventSignalPointerSnap => crate::signal::Change::Enable.title(),
            Self::RestoreSignalPointerSnap => crate::signal::Change::Restore.title(),
        }
    }

    pub(crate) fn package(self) -> Option<&'static str> {
        Some(match self {
            Self::RemoveLibreoffice => "libreoffice-fresh",
            Self::RemoveLocalsend => "localsend",
            Self::RemoveObsidian => "obsidian",
            Self::RemovePinta => "pinta",
            _ => return None,
        })
    }

    fn all() -> impl Iterator<Item = Self> {
        Self::CATEGORIES.into_iter().flatten().copied()
    }
}

fn unique_map<'de, D, K, V>(deserializer: D) -> Result<BTreeMap<K, V>, D::Error>
where
    D: Deserializer<'de>,
    K: Deserialize<'de> + Ord,
    V: Deserialize<'de>,
{
    struct Unique<K, V>(PhantomData<(K, V)>);
    impl<'de, K, V> de::Visitor<'de> for Unique<K, V>
    where
        K: Deserialize<'de> + Ord,
        V: Deserialize<'de>,
    {
        type Value = BTreeMap<K, V>;
        fn expecting(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
            out.write_str("an object without repeated choice names")
        }
        fn visit_map<M: de::MapAccess<'de>>(self, mut map: M) -> Result<Self::Value, M::Error> {
            let mut result = BTreeMap::new();
            while let Some((key, value)) = map.next_entry()? {
                if result.insert(key, value).is_some() {
                    return Err(de::Error::custom("duplicate choice"));
                }
            }
            Ok(result)
        }
    }
    deserializer.deserialize_map(Unique(PhantomData))
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
enum LegacyLauncherAction {
    Hide,
    Restore,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Choices {
    version: u8,
    #[serde(deserialize_with = "unique_map")]
    options: BTreeMap<Id, bool>,
    #[serde(deserialize_with = "unique_map")]
    webapps: BTreeMap<String, Option<LegacyLauncherAction>>,
}

impl Default for Choices {
    fn default() -> Self {
        Self {
            version: VERSION,
            options: Id::all().map(|id| (id, false)).collect(),
            webapps: BTreeMap::new(),
        }
    }
}

impl Choices {
    pub(crate) fn enabled(&self, id: Id) -> bool {
        self.options[&id]
    }

    pub(crate) fn toggle(&mut self, id: Id) {
        self.options.insert(id, !self.enabled(id));
    }

    pub(crate) fn count(&self) -> usize {
        self.options.values().filter(|enabled| **enabled).count()
    }

    fn validate(&self) -> Result<(), Error> {
        if self.version != VERSION
            || self.options.len() != Id::all().count()
            || self.webapps.len() > MAX_LAUNCHERS
            || self.webapps.keys().any(|name| !webapps::valid_name(name))
        {
            return Err(BAD);
        }
        // Preserve inert v1 rows, but never silently drop a pending action.
        if self.webapps.values().any(Option::is_some) {
            return Err(LAUNCHERS_DEFERRED);
        }
        Ok(())
    }
}

pub(crate) struct Store {
    home: PathBuf,
    relative: PathBuf,
    uid: u32,
    directory: Option<OwnedFd>,
    file: Option<Snapshot>,
}

impl Store {
    pub(crate) fn open() -> Result<(Self, Choices), Error> {
        let uid = crate::audit::desktop_uid().ok_or(UNSAFE)?;
        let home = env::var_os("HOME").map(PathBuf::from).ok_or(UNSAFE)?;
        let xdg = env::var_os("XDG_CONFIG_HOME").map(PathBuf::from);
        let relative = crate::audit::xdg_at(&home, xdg.as_deref(), ".config")
            .and_then(|path| {
                path.strip_prefix(&home)
                    .ok()
                    .map(|relative| relative.join("a-la-carchy"))
            })
            .ok_or(UNSAFE)?;
        let mut store = Self {
            home,
            relative,
            uid,
            directory: None,
            file: None,
        };
        let root = localfs::open_owned_dir(&store.home, uid).map_err(|_| UNSAFE)?;
        store.directory = localfs::owned_below(&root, &store.relative, uid).map_err(|_| UNSAFE)?;
        let mut choices = if let Some(dir) = &store.directory {
            store.file = store.read(dir)?;
            match &store.file {
                Some(file) => crate::json_object::decode(&file.value).map_err(|_| BAD)?,
                None => Choices::default(),
            }
        } else {
            Choices::default()
        };
        // Profiles from before the Signal option must still open without
        // staging either new action or rewriting the file during a read.
        for &id in Id::SIGNAL {
            choices.options.entry(id).or_insert(false);
        }
        choices.validate()?;
        Ok((store, choices))
    }

    fn read(&self, dir: &OwnedFd) -> Result<Option<Snapshot>, Error> {
        match localfs::read_at(dir, OsStr::new(FILE), self.uid, LIMIT).map_err(|_| UNSAFE)? {
            Entry::Missing => Ok(None),
            Entry::File(file) if file.stat.st_mode & 0o077 == 0 => {
                file.require_plain().map_err(|_| UNSAFE)?;
                Ok(Some(file))
            }
            _ => Err(UNSAFE),
        }
    }

    pub(crate) fn save(&mut self, choices: &Choices) -> Result<(), Error> {
        choices.validate()?;
        let mut bytes = serde_json::to_vec_pretty(choices).map_err(|_| SAVE)?;
        bytes.push(b'\n');
        if bytes.len() > LIMIT {
            return Err(SAVE);
        }
        let root = localfs::open_owned_dir(&self.home, self.uid).map_err(|_| DRIFT)?;
        let current = localfs::owned_below(&root, &self.relative, self.uid).map_err(|_| DRIFT)?;
        let same_dir = |a: &OwnedFd, b: &OwnedFd| {
            fs::fstat(a)
                .and_then(|left| fs::fstat(b).map(|right| localfs::same_inode(&left, &right)))
                == Ok(true)
        };
        let dir = match (&self.directory, current) {
            (Some(expected), Some(current)) if same_dir(expected, &current) => current,
            (None, None) => {
                localfs::create_owned_below(&root, &self.relative, self.uid).map_err(|_| SAVE)?
            }
            _ => return Err(DRIFT),
        };
        let leaf = OsStr::new(FILE);
        match &self.file {
            Some(old) => {
                if old.still_at(&dir, leaf) != Ok(true) {
                    return Err(DRIFT);
                }
                if old.value != bytes {
                    localfs::restore_at(&dir, leaf, old, Some(&bytes)).map_err(|_| SAVE)?;
                }
            }
            None => localfs::publish_new_at(&dir, leaf, self.uid, &bytes).map_err(|_| SAVE)?,
        }
        let visible = localfs::open_owned_dir(&self.home, self.uid)
            .and_then(|root| localfs::owned_below(&root, &self.relative, self.uid))
            .map_err(|_| SAVE)?
            .filter(|current| same_dir(&dir, current))
            .ok_or(SAVE)?;
        let saved = self
            .read(&visible)?
            .filter(|file| file.value == bytes)
            .ok_or(SAVE)?;
        self.file = Some(saved);
        self.directory = Some(visible);
        Ok(())
    }
}
