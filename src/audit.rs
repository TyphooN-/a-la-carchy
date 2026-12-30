use crate::localfs::{self, Entry};
use crate::packages::{KEEPASS, ONE_PASSWORD, OPTIONAL, Packages};
use rustix::fs::{self, AtFlags, FileType, Mode, OFlags};
use rustix::{fd::OwnedFd, io::Errno};
use serde::Deserialize;
use std::env;
use std::ffi::OsStr;
use std::fs::File;
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};

pub const UPSTREAM: &str = "ac7ea1ea12feaaa77a281d6e1aa79fe29b60b258";
const EXTENSIONS: &[(&str, &str)] = &[
    (
        "1Password extension registration (Chrome)",
        "/usr/share/google-chrome/extensions/aeblfdkhhhdcdjpifhhbdiojplfjncoa.json",
    ),
    (
        "1Password extension registration (Chromium / Brave)",
        "/usr/share/chromium/extensions/aeblfdkhhhdcdjpifhhbdiojplfjncoa.json",
    ),
    (
        "Claude external extension registration (Chrome)",
        "/usr/share/google-chrome/extensions/fcoeoabgfenejglbffodgkkbkcdhcgfn.json",
    ),
    (
        "Claude external extension registration (Chromium / Brave)",
        "/usr/share/chromium/extensions/fcoeoabgfenejglbffodgkkbkcdhcgfn.json",
    ),
    (
        "Claude external extension registration (Edge)",
        "/usr/share/microsoft-edge/extensions/fcoeoabgfenejglbffodgkkbkcdhcgfn.json",
    ),
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Presence {
    Present,
    Absent,
    Unknown,
}

const CLIPBOARD_ID: &str = "omarchy.clipboard";

#[derive(Deserialize)]
struct ClipboardConfig {
    #[serde(default, rename = "disabledPlugins")]
    disabled_plugins: Vec<String>,
}

pub(crate) enum ClipboardPolicy {
    NoConfig,
    NotDisabled,
    Disabled,
}

pub(crate) fn saved_clipboard_policy() -> Option<ClipboardPolicy> {
    let uid = rustix::process::getuid();
    if uid != rustix::process::geteuid() {
        return None;
    }
    let home = PathBuf::from(env::var_os("HOME")?);
    let uid = uid.as_raw();
    let root = localfs::open_owned_dir(&home, uid).ok()?;
    // Quickshell uses this path even when XDG_CONFIG_HOME is set.
    let Some(dir) = localfs::owned_below(&root, Path::new(".config/omarchy"), uid).ok()? else {
        return Some(ClipboardPolicy::NoConfig);
    };
    match localfs::read_at(&dir, OsStr::new("shell.json"), uid, 256 * 1024).ok()? {
        Entry::Missing => Some(ClipboardPolicy::NoConfig),
        Entry::Unsupported => None,
        Entry::File(file) => {
            // Match a named top-level field only. Reject repeated fields rather
            // than reporting a best guess for an ambiguous file.
            let config: ClipboardConfig = crate::json_object::decode(&file.value).ok()?;
            Some(
                if config.disabled_plugins.iter().any(|id| id == CLIPBOARD_ID) {
                    ClipboardPolicy::Disabled
                } else {
                    ClipboardPolicy::NotDisabled
                },
            )
        }
    }
}

fn normal_absolute(path: &Path) -> bool {
    path.is_absolute()
        && path
            .components()
            .all(|p| matches!(p, Component::RootDir | Component::Normal(_)))
}

pub(crate) fn xdg_at(home: &Path, custom: Option<&Path>, default: &str) -> Option<PathBuf> {
    if !normal_absolute(home) || home == Path::new("/") {
        return None;
    }
    let root = custom
        .filter(|p| !p.as_os_str().is_empty())
        .map_or_else(|| home.join(default), Path::to_path_buf);
    (normal_absolute(&root) && root != home && root.starts_with(home)).then_some(root)
}

pub(crate) fn home_root(key: Option<&str>, default: &str) -> Option<PathBuf> {
    let home = env::var_os("HOME").map(PathBuf::from)?;
    let custom = key.and_then(env::var_os).map(PathBuf::from);
    xdg_at(&home, custom.as_deref(), default)
}

pub(crate) fn data_home() -> Option<PathBuf> {
    home_root(Some("XDG_DATA_HOME"), ".local/share")
}

pub(crate) fn uses_default_data_dirs() -> bool {
    env::var_os("XDG_DATA_DIRS")
        .is_none_or(|dirs| dirs.is_empty() || dirs == "/usr/local/share:/usr/share")
}

pub(crate) fn no_launcher_at(path: &Path) -> bool {
    presence(path, false) == Presence::Absent
}

fn presence(path: &Path, expect_directory: bool) -> Presence {
    if !normal_absolute(path) || path == Path::new("/") {
        return Presence::Unknown;
    }
    // Never reopen an already checked ancestor by name. O_PATH does not
    // open directories for reading, and leaf inspection is metadata only.
    let flags = OFlags::PATH | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    let Ok(mut dir) = fs::open("/", flags, Mode::empty()) else {
        return Presence::Unknown;
    };
    let mut rest = path.components().skip(1).peekable();
    while let Some(component) = rest.next() {
        let name = component.as_os_str();
        if rest.peek().is_none() {
            return match fs::statat(&dir, name, AtFlags::SYMLINK_NOFOLLOW) {
                Ok(st) => {
                    let kind = FileType::from_raw_mode(st.st_mode);
                    let expected = if expect_directory {
                        FileType::Directory
                    } else {
                        FileType::RegularFile
                    };
                    if kind == expected {
                        Presence::Present
                    } else {
                        Presence::Unknown
                    }
                }
                Err(Errno::NOENT) => Presence::Absent,
                Err(_) => Presence::Unknown,
            };
        }
        match fs::openat(&dir, name, flags, Mode::empty()) {
            Ok(child) => dir = child,
            Err(Errno::NOENT) => return Presence::Absent,
            Err(_) => return Presence::Unknown,
        }
    }
    Presence::Unknown
}

pub(crate) fn check_data(root: Option<&Path>, suffix: &str, dir: bool) -> Presence {
    root.map_or(Presence::Unknown, |p| presence(&p.join(suffix), dir))
}

fn show_presence(out: &mut impl Write, label: &str, result: Presence) -> io::Result<()> {
    let (state, detail) = match result {
        Presence::Present => ("Review", "present at the checked location"),
        Presence::Absent => ("Absent", "not found at the checked location"),
        Presence::Unknown => ("Unknown", "could not check safely"),
    };
    writeln!(out, "  {state:7} {label}: {detail}")
}

pub(crate) fn clipboard_locations() -> [(&'static str, &'static str, Presence); 3] {
    let fixed_state = home_root(None, ".local/state");
    let state = home_root(Some("XDG_STATE_HOME"), ".local/state");
    // Only the text-history path is fixed regardless of XDG_STATE_HOME.
    [
        (
            "clipboard.history",
            "Omarchy clipboard history file",
            fixed_state.as_deref(),
            "omarchy/clipboard-history.json",
            false,
        ),
        (
            "clipboard.images",
            "Omarchy clipboard image directory",
            state.as_deref(),
            "omarchy/clipboard-images",
            true,
        ),
        (
            "clipboard.open",
            "Omarchy clipboard opened-copy directory",
            state.as_deref(),
            "omarchy/clipboard-open",
            true,
        ),
    ]
    .map(|(id, label, root, suffix, dir)| (id, label, check_data(root, suffix, dir)))
}

fn clipboard_storage(out: &mut impl Write) -> io::Result<bool> {
    let mut all_known = true;
    for (_, label, result) in clipboard_locations() {
        show_presence(out, label, result)?;
        all_known &= result != Presence::Unknown;
    }
    Ok(all_known)
}

pub(crate) fn clipboard(out: &mut impl Write) -> io::Result<bool> {
    writeln!(out, "\nOmarchy clipboard history")?;
    let policy = saved_clipboard_policy();
    let label = match policy {
        Some(ClipboardPolicy::NoConfig) => {
            "No saved shell configuration; the stock default is enabled."
        }
        Some(ClipboardPolicy::NotDisabled) => {
            "The saved file does not disable the stock clipboard plugin."
        }
        Some(ClipboardPolicy::Disabled) => {
            "The saved file requests the stock clipboard plugin be disabled."
        }
        None => "Cannot safely read the saved clipboard setting.",
    };
    writeln!(out, "  {label}")?;
    writeln!(
        out,
        "  This is not a live recorder check; other clipboard managers are not inspected."
    )?;
    let paths_known = clipboard_storage(out)?;
    writeln!(
        out,
        "\n  To stop the stock plugin: omarchy plugin disable {CLIPBOARD_ID}"
    )?;
    writeln!(
        out,
        "  Disabling keeps history. To clear it, use Clear History in the stock"
    )?;
    writeln!(
        out,
        "  Clipboard Manager before disabling. Manually opened copies are separate."
    )?;
    writeln!(out, "  Nothing changed. No history contents were read.")?;
    Ok(policy.is_some() && paths_known)
}

fn read_small(path: &Path, limit: u64) -> Option<String> {
    let mut raw = Vec::new();
    File::open(path)
        .ok()?
        .take(limit + 1)
        .read_to_end(&mut raw)
        .ok()?;
    if raw.len() as u64 > limit {
        return None;
    }
    String::from_utf8(raw).ok()
}

fn sysctl_number(value: &str, ceiling: u8) -> Option<u8> {
    let v = value.trim().parse::<u8>().ok()?;
    (v <= ceiling).then_some(v)
}

fn legacy_sysctl(
    directory: &Result<OwnedFd, Errno>,
    id: &str,
    key: &str,
    target: u8,
    current: Option<u8>,
) -> &'static str {
    let dir = match directory {
        Ok(dir) => dir,
        Err(Errno::NOENT) => return "not found",
        Err(_) => return "could not check safely",
    };
    let name = format!("99-a-la-carchy-{id}.conf");
    match localfs::read_at(dir, OsStr::new(&name), 0, 4096) {
        Ok(Entry::Missing) => "not found",
        Ok(Entry::File(file)) => {
            // Match the legacy renderer, not arbitrary sysctl syntax. A match
            // proves neither journal ownership nor systemd precedence.
            let expected = format!(
                "# >>> a-la-carchy OS Hardening {id}\n{key} = {target}\n# <<< a-la-carchy OS Hardening {id}\n"
            );
            if file.value != expected.as_bytes() {
                return "different contents; not evaluated";
            }
            match current {
                Some(v) if v == target => "template matches; runtime matches",
                Some(_) => "template matches; runtime differs",
                None => "template matches; runtime unknown",
            }
        }
        Ok(Entry::Unsupported) | Err(_) => "could not check safely",
    }
}

pub fn desktop_uid() -> Option<u32> {
    let uid = rustix::process::getuid();
    (!uid.is_root() && rustix::process::geteuid() == uid).then(|| uid.as_raw())
}

pub fn summary(
    out: &mut impl Write,
    packages: Option<&Packages>,
    detailed: bool,
) -> io::Result<()> {
    writeln!(out, "A La Carchy  —  Privacy & debloat")?;
    writeln!(out, "Local checks only. Nothing changed.\n")?;
    if let Some(pkgs) = packages {
        if pkgs.contains_key(KEEPASS) {
            writeln!(
                out,
                "  OK      KeePassXC package installed (vault not inspected)"
            )?;
        } else {
            writeln!(
                out,
                "  Review  KeePassXC not installed; recommended password manager"
            )?;
        }
        let found: Vec<_> = ONE_PASSWORD
            .iter()
            .filter(|&&p| pkgs.contains_key(p))
            .copied()
            .collect();
        if found.is_empty() {
            writeln!(out, "  OK      No known 1Password packages found")?;
        } else {
            writeln!(out, "  Review  1Password packages: {}", found.join(", "))?;
        }
        let found = OPTIONAL
            .iter()
            .filter(|&&(p, _)| pkgs.contains_key(p))
            .count();
        writeln!(
            out,
            "  Review  {found} optional apps available for individual review"
        )?;
    } else {
        writeln!(
            out,
            "  Unknown Package inventory unavailable; no removals can be planned"
        )?;
    }
    if detailed {
        details(out, packages)?;
    } else {
        writeln!(
            out,
            "\nSee `a-la-carchy scan --details` for traces and security checks."
        )?;
    }
    Ok(())
}

fn details(out: &mut impl Write, pkgs: Option<&Packages>) -> io::Result<()> {
    writeln!(out, "\nDesktop traces (presence only)")?;
    let mut registration_unknown = false;
    for &(label, path) in EXTENSIONS {
        let result = presence(Path::new(path), false);
        registration_unknown |= result == Presence::Unknown;
        show_presence(out, label, result)?;
    }
    writeln!(
        out,
        "  Registration presence does not establish browser installation, activation, or data access."
    )?;
    if registration_unknown {
        writeln!(
            out,
            "  Unknown registrations are inconclusive even when package inventory succeeds."
        )?;
    }
    show_presence(
        out,
        "Shared GTK recent-file index",
        check_data(data_home().as_deref(), "recently-used.xbel", false),
    )?;
    show_presence(
        out,
        "Shared thumbnail directory",
        check_data(
            home_root(Some("XDG_CACHE_HOME"), ".cache").as_deref(),
            "thumbnails",
            true,
        ),
    )?;
    let state = home_root(Some("XDG_STATE_HOME"), ".local/state");
    clipboard_storage(out)?;
    writeln!(
        out,
        "          Review the saved policy: a-la-carchy clipboard"
    )?;
    let mut review_recovery = false;
    for (label, journal, guidance) in [
        (
            "Legacy recent-files journal",
            crate::recents::JOURNAL,
            ("Preview", "recents plan restore"),
        ),
        (
            "Legacy indexing journal",
            crate::indexing::JOURNAL,
            ("Review", "indexing review"),
        ),
        (
            "Legacy thumbnails journal",
            crate::recents::THUMBNAILS_JOURNAL,
            ("Preview", "thumbnails plan restore"),
        ),
    ] {
        let result = check_data(state.as_deref(), journal, false);
        show_presence(out, label, result)?;
        if let Presence::Present = result {
            let (verb, command) = guidance;
            writeln!(out, "          {verb}: a-la-carchy {command}")?;
        }
        review_recovery |= result != Presence::Absent;
    }
    if review_recovery {
        writeln!(
            out,
            "  Keep unresolved journals. Use the recovery guidance above or see LEGACY.md."
        )?;
    }
    show_presence(
        out,
        "Legacy hardening journals",
        check_data(state.as_deref(), "a-la-carchy/hardening", true),
    )?;
    if let Some(pkgs) = pkgs {
        if pkgs.contains_key("folio") {
            writeln!(
                out,
                "  Review  Folio is installed; see a-la-carchy review for saved choices, not live recording"
            )?;
        }
        if pkgs.contains_key("google-chrome") || pkgs.contains_key("chromium") {
            writeln!(
                out,
                "  Review  Chromium-family browser installed; profile, sync and policy not inspected"
            )?;
        }
    }
    writeln!(out, "\nKernel runtime settings (not persistent policy)")?;
    let legacy_dir = localfs::open_owned_dir(Path::new("/etc/sysctl.d"), 0);
    // The last field is the old template value, not a grade. For example,
    // both BPF disabled values pass the runtime check, but 1 differs from 2.
    for (id, name, path, minimum, maximum, target) in [
        (
            "kptr",
            "kernel.kptr_restrict",
            "/proc/sys/kernel/kptr_restrict",
            2,
            2,
            2,
        ),
        (
            "dmesg",
            "kernel.dmesg_restrict",
            "/proc/sys/kernel/dmesg_restrict",
            1,
            1,
            1,
        ),
        (
            "ptrace",
            "kernel.yama.ptrace_scope",
            "/proc/sys/kernel/yama/ptrace_scope",
            1,
            3,
            1,
        ),
        (
            "bpf",
            "kernel.unprivileged_bpf_disabled",
            "/proc/sys/kernel/unprivileged_bpf_disabled",
            1,
            2,
            2,
        ),
    ] {
        let current = read_small(Path::new(path), 64).and_then(|v| sysctl_number(&v, maximum));
        match current {
            Some(v) => writeln!(
                out,
                "  {:7} {name}={v}",
                if v >= minimum { "OK" } else { "Review" }
            )?,
            None => writeln!(out, "  Unknown {name}")?,
        }
        writeln!(
            out,
            "          Legacy drop-in: {}",
            legacy_sysctl(&legacy_dir, id, name, target, current)
        )?;
    }
    writeln!(
        out,
        "  Only A La Carchy's fixed files are checked. Boot precedence not checked."
    )?;
    writeln!(
        out,
        "\nNot checked: vaults, per-app history, recents policy, or clipboard capture,"
    )?;
    writeln!(
        out,
        "clipboard contents, active services, browser data or traffic, boot or encryption."
    )?;
    writeln!(out, "Source compatibility pin: Omarchy quattro {UPSTREAM}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_invalid_xdg_locations_before_probing() {
        let home = Path::new("/home/tester");
        assert_eq!(xdg_at(home, None, ".cache").unwrap(), home.join(".cache"));
        for bad in [
            "/other/cache",
            "relative",
            "/home/tester/../tester/cache",
            "/home/tester2/cache",
            "/home/tester",
        ] {
            assert!(xdg_at(home, Some(Path::new(bad)), ".cache").is_none());
        }
    }

    #[test]
    fn unreadable_inventory_is_not_clean() {
        let mut out = Vec::new();
        summary(&mut out, None, false).unwrap();
        let text = String::from_utf8(out).unwrap();
        assert!(text.contains("Unknown Package inventory unavailable"));
        assert!(!text.contains("No known 1Password"));
    }

    #[test]
    fn only_known_kernel_values_become_status() {
        assert_eq!(sysctl_number(" 2\n", 3), Some(2));
        assert_eq!(sysctl_number("4\n", 3), None);
        assert_eq!(sysctl_number("1\n0", 3), None);
    }
}
