//! Read-only observations for the native window. Never serialize raw probe data.
use crate::audit::{self, ClipboardPolicy, Presence};
use crate::packages::{KEEPASS, ONE_PASSWORD, PackageIo, Packages};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::io::{self, Read, Write};

// Source reference for this inventory only, not the installed version or the
// independent, deliberately narrower allowlist for package transactions.
const CATALOG: &str = "3bb4045950d5d7d476295912c3ee306acb59a776";
const PREINSTALLS: &[(&str, &str)] = &[
    ("aether", "Aether"),
    ("cliamp", "Cliamp"),
    ("libreoffice-fresh", "LibreOffice"),
    ("obsidian", "Obsidian"),
    ("omacut", "Omacut"),
    ("monologue", "Monologue"),
    ("omacalc", "Omacalc"),
    ("omawrite", "Omawrite"),
    ("hype", "Hype"),
    ("signed", "Signed"),
    ("fantasi", "Fantasi"),
    ("flowtunes", "Flowtunes"),
];

#[derive(Serialize)]
struct Snapshot {
    schema: u8,
    catalog: &'static str,
    rows: Vec<Row>,
    #[serde(flatten)]
    comparison: Option<Comparison>,
}

#[derive(Serialize)]
struct Row {
    id: String,
    section: &'static str,
    label: &'static str,
    value: &'static str,
    detail: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    before: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    change: Option<&'static str>,
}

impl Snapshot {
    fn add(
        &mut self,
        id: impl Into<String>,
        section: &'static str,
        label: &'static str,
        value: &'static str,
        detail: &'static str,
    ) {
        self.rows.push(Row {
            id: id.into(),
            section,
            label,
            value,
            detail,
            before: None,
            change: None,
        });
    }

    fn privacy(&mut self) {
        let policy = match audit::saved_clipboard_policy() {
            Some(ClipboardPolicy::Disabled) => "Disabled",
            Some(ClipboardPolicy::NotDisabled) => "Not disabled",
            Some(ClipboardPolicy::NoConfig) => "No config",
            None => "Unknown",
        };
        self.add("clipboard.policy", "Privacy", "Clipboard plugin", policy,
            "Saved Omarchy selection only. The stock default is enabled. Check Clipboard Manager for live capture; disabling the plugin does not erase history.");
        for (id, label, state) in audit::clipboard_locations() {
            self.add(id, "Privacy", label, presence(state), "Storage location only. Contents were not read. Use Clipboard Manager to review history; opened copies are separate.");
        }
        let data = audit::data_home();
        let cache = audit::home_root(Some("XDG_CACHE_HOME"), ".cache");
        self.add("gtk.recents", "Privacy", "Shared recent files", presence(audit::check_data(data.as_deref(), "recently-used.xbel", false)),
            "Only the shared GTK index location was checked. Stopping new recording and deleting existing history are separate decisions.");
        self.add("cache.thumbnails", "Privacy", "Shared thumbnails", presence(audit::check_data(cache.as_deref(), "thumbnails", true)),
            "Directory only. Its presence does not prove that an app is saving previews. Check each file manager's settings.");
        let state = audit::home_root(Some("XDG_STATE_HOME"), ".local/state");
        for (id, label, path, detail) in [
            (
                "journal.recents",
                "Recent files journal",
                crate::recents::JOURNAL,
                "Keep the journal. Check ownership and conflicts with a-la-carchy recents plan restore before considering recovery.",
            ),
            (
                "journal.indexing",
                "Indexing journal",
                crate::indexing::JOURNAL,
                "Check a-la-carchy indexing review. A journal alone does not establish the service state or permission to restore.",
            ),
            (
                "journal.thumbnails",
                "Thumbnails journal",
                crate::recents::THUMBNAILS_JOURNAL,
                "Keep the journal. Use a-la-carchy thumbnails plan restore to preview the recorded Nautilus change.",
            ),
        ] {
            let found = audit::check_data(state.as_deref(), path, false);
            let advice = match found {
                Presence::Present => detail,
                Presence::Absent => {
                    "No journal at the checked location. This does not tell us which settings are active."
                }
                Presence::Unknown => {
                    "Could not check this journal safely. Keep existing files and check the recovery guide before making changes."
                }
            };
            self.add(id, "Recovery", label, presence(found), advice);
        }
    }

    fn folio(&mut self) {
        let options = saved_folio();
        for (id, label, key, fallback) in [
            ("folio.record", "Record opened files", "recordRecents", ""),
            ("folio.show", "Show recent files", "showRecents", ""),
            (
                "folio.save",
                "Save previews",
                "saveThumbnails",
                "cacheThumbnails",
            ),
            (
                "folio.reuse",
                "Reuse previews",
                "reuseThumbnails",
                "cacheThumbnails",
            ),
            (
                "folio.sorts",
                "Remember folder sorting",
                "rememberFolderSorts",
                "rememberActivity",
            ),
            (
                "folio.plugins",
                "Remember plugin items",
                "rememberPluginItems",
                "rememberActivity",
            ),
        ] {
            let value = match &options {
                None => "Unknown",
                Some(settings) => match settings.get(key).or_else(|| settings.get(fallback)) {
                    Some(true) => "On",
                    Some(false) => "Off",
                    None => "Unset",
                },
            };
            self.add(id, "Folio", label, value,
                "Saved choice only. Files and the chooser may apply other restrictions. If available, check Ctrl+, then Privacy. Missing settings do not prove recording is off.");
        }
    }

    fn launchers(&mut self) {
        let apps = crate::webapps::Launchers::open();
        for line in include_str!("launchers.sha256").lines() {
            let (digest, name) = line.split_once("  ").expect("embedded launcher catalog");
            let value = match &apps {
                Ok(Some(apps)) => apps.compare(name, digest),
                Ok(None) => "Absent",
                Err(_) => "Unknown",
            };
            let id = format!("launcher.{}", name.to_ascii_lowercase().replace(' ', "-"));
            self.add(id, "Launchers", name, value,
                "Compared with the reference web launcher, not your browser data. Regions and versions differ. Keep customized entries. Use a-la-carchy webapps to list other recognized launchers.");
        }
    }

    fn packages(&mut self, installed: Option<&Packages>) {
        let status = |ids: &[&str]| match installed {
            None => "Unknown",
            Some(pkgs) if ids.iter().any(|id| pkgs.contains_key(*id)) => "Installed",
            Some(_) => "Absent",
        };
        self.add("package.1password", "Other apps", "1Password", status(ONE_PASSWORD),
            "Includes known desktop and CLI variants. Verify access and recovery in KeePassXC before retirement. Omarchy service removal also deletes local data.");
        for (id, label, detail) in [
            (
                KEEPASS,
                "KeePassXC",
                "Installation does not migrate a vault. Check the password guide and verify recovery separately.",
            ),
            (
                "folio",
                "Folio",
                "Package only. If available, open Files or the chooser and press Ctrl+, for Privacy. A legacy manifest cannot verify current recording.",
            ),
            (
                "localsend",
                "LocalSend",
                "In the reference base, outside the Remove Preinstalls list. Installation does not establish network activity.",
            ),
            (
                "pinta",
                "Pinta",
                "No longer a reference preinstall. It may have been kept deliberately. Check before removing it.",
            ),
        ] {
            self.add(
                format!("package.{id}"),
                "Other apps",
                label,
                status(&[id]),
                detail,
            );
        }
        for &(id, label) in PREINSTALLS {
            self.add(format!("package.{id}"), "Preinstalls", label, status(&[id]),
                "Listed by Remove Preinstalls at the reference revision. That does not establish how it got here. Review individual packages before removal.");
        }
    }
}

// Folio #439 saves a flat object of booleans. Report explicit settings only:
// no profile initialization, default inference, or assumption about live readers.
fn saved_folio() -> Option<BTreeMap<String, bool>> {
    use crate::localfs;
    let uid = audit::desktop_uid()?;
    let path = audit::home_root(Some("XDG_CONFIG_HOME"), ".config")?.join("folio");
    let dir = localfs::open_owned_dir(&path, uid).ok()?;
    let localfs::Entry::File(file) =
        localfs::read_at(&dir, OsStr::new("privacy.json"), uid, 8192).ok()?
    else {
        return None;
    };
    let mut input = serde_json::Deserializer::from_slice(&file.value);
    let settings = UniqueOptions::deserialize(&mut input).ok()?;
    input.end().ok()?;
    Some(settings.0)
}

struct UniqueOptions(BTreeMap<String, bool>);

impl<'de> Deserialize<'de> for UniqueOptions {
    fn deserialize<D: serde::Deserializer<'de>>(input: D) -> Result<Self, D::Error> {
        struct Options;
        impl<'de> serde::de::Visitor<'de> for Options {
            type Value = UniqueOptions;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("a Folio preferences object")
            }
            fn visit_map<M: serde::de::MapAccess<'de>>(
                self,
                mut fields: M,
            ) -> Result<Self::Value, M::Error> {
                let mut values = BTreeMap::new();
                while let Some((name, value)) = fields.next_entry::<String, bool>()? {
                    if name.is_empty() || values.insert(name, value).is_some() {
                        return Err(serde::de::Error::custom("ambiguous Folio preference"));
                    }
                }
                Ok(UniqueOptions(values))
            }
        }
        input.deserialize_map(Options)
    }
}

fn presence(state: Presence) -> &'static str {
    match state {
        Presence::Present => "Present",
        Presence::Absent => "Absent",
        Presence::Unknown => "Unknown",
    }
}

const LIMIT: usize = 64 * 1024;

#[derive(Serialize)]
struct Comparison {
    #[serde(rename = "previousCatalog")]
    previous_catalog: String,
    retired: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Baseline {
    schema: u8,
    catalog: String,
    rows: Vec<crate::json_object::Object<Previous>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Previous {
    id: String,
    value: String,
    // Never render old prose. Only the current binary supplies instructions.
    #[serde(rename = "label")]
    _label: String,
    #[serde(rename = "section")]
    _section: String,
    #[serde(rename = "detail")]
    _detail: String,
}

fn bad_snapshot() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "Expected one complete a-la-carchy review snapshot (schema 1, at most 64 KiB).",
    )
}

impl Baseline {
    fn read(input: impl Read) -> io::Result<Self> {
        let mut bytes = Vec::new();
        input.take((LIMIT + 1) as u64).read_to_end(&mut bytes)?;
        if bytes.len() > LIMIT {
            return Err(bad_snapshot());
        }
        let report: Self = crate::json_object::decode(&bytes).map_err(|_| bad_snapshot())?;
        if report.schema != 1
            || report.catalog.len() != 40
            || !report
                .catalog
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || !(1..=256).contains(&report.rows.len())
        {
            return Err(bad_snapshot());
        }
        Ok(report)
    }
}

fn valid_value(id: &str, value: &str) -> bool {
    let Some((group, key)) = id.split_once('.') else {
        return false;
    };
    if key.is_empty()
        || key.len() > 64
        || !key
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
    {
        return false;
    }
    let choices: &[&str] = match (group, key) {
        ("package", _) => &["Installed", "Absent"],
        ("launcher", _) => &[
            "Matches stock",
            "Different",
            "Set aside",
            "Conflict",
            "Absent",
        ],
        ("folio", _) => &["On", "Off", "Unset"],
        ("clipboard", "policy") => &["Disabled", "Not disabled", "No config"],
        ("clipboard" | "gtk" | "cache" | "journal", _) => &["Present", "Absent"],
        _ => return false,
    };
    value == "Unknown" || choices.contains(&value)
}

impl Snapshot {
    fn compare(&mut self, baseline: Baseline) -> io::Result<()> {
        let mut old = BTreeMap::new();
        for crate::json_object::Object(row) in baseline.rows {
            if !valid_value(&row.id, &row.value) || old.insert(row.id, row.value).is_some() {
                return Err(bad_snapshot());
            }
        }
        let same_catalog = self.catalog == baseline.catalog;
        for row in &mut self.rows {
            row.before = old.remove(&row.id);
            row.change = Some(match row.before.as_deref() {
                None if same_catalog => return Err(bad_snapshot()),
                None => "New check",
                Some("Unknown") => "Unverified",
                Some(_) if row.value == "Unknown" => "Unverified",
                Some(prev) if prev == row.value => "Unchanged",
                Some(_) => "Changed",
            });
        }
        if same_catalog && !old.is_empty() {
            return Err(bad_snapshot());
        }
        self.comparison = Some(Comparison {
            previous_catalog: baseline.catalog,
            retired: old.len(),
        });
        Ok(())
    }
}

pub(crate) fn write(
    out: &mut impl Write,
    pm: &impl PackageIo,
    input: Option<impl Read>,
) -> io::Result<()> {
    let baseline = input.map(Baseline::read).transpose()?;
    let mut current = Snapshot {
        schema: 1,
        catalog: CATALOG,
        rows: Vec::new(),
        comparison: None,
    };
    current.privacy();
    current.folio();
    current.packages(pm.installed().ok().as_ref());
    current.launchers();
    if let Some(old) = baseline {
        current.compare(old)?;
    }
    let bytes = serde_json::to_vec(&current)?;
    if bytes.len() >= LIMIT {
        return Err(io::Error::other("Review exceeds its output limit."));
    }
    out.write_all(&bytes)?;
    writeln!(out)
}
