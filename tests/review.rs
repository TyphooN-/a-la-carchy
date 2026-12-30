use serde_json::Value;
use std::fs;
use std::os::unix::fs::symlink;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

struct Home(PathBuf);

impl Home {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().canonicalize().unwrap().join(format!(
            "alc-review-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn put(&self, path: &str, data: &str) {
        let path = self.0.join(path);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, data).unwrap();
    }

    fn command(&self) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_a-la-carchy"));
        cmd.env_clear().env("HOME", &self.0).arg("review");
        cmd
    }

    fn scan(&self) -> Value {
        report(self.command().output().unwrap())
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

fn report(run: Output) -> Value {
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert!(run.stderr.is_empty());
    assert!(run.stdout.len() <= 65536);
    serde_json::from_slice(&run.stdout).unwrap()
}

fn row<'a>(report: &'a Value, id: &str) -> &'a Value {
    report["rows"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["id"] == id)
        .unwrap_or_else(|| panic!("missing {id}"))
}

#[test]
fn snapshot_separates_saved_policy_from_storage_and_never_prints_contents() {
    let home = Home::new();
    let config = r#"{"disabledPlugins":["omarchy.clipboard"],"private":"not-for-output"}"#;
    home.put(".config/omarchy/shell.json", config);
    home.put(
        ".local/state/omarchy/clipboard-history.json",
        "not-for-output",
    );
    home.put(".local/share/recently-used.xbel", "not-for-output");
    home.put(
        ".local/state/a-la-carchy/privacy/recent.json",
        "not-for-output",
    );
    let scan = home.scan();
    assert_eq!(scan["schema"], 1);
    assert_eq!(scan["catalog"], "3bb4045950d5d7d476295912c3ee306acb59a776");
    assert_eq!(row(&scan, "clipboard.policy")["value"], "Disabled");
    assert_eq!(row(&scan, "clipboard.history")["value"], "Present");
    assert_eq!(row(&scan, "gtk.recents")["value"], "Present");
    assert_eq!(row(&scan, "journal.recents")["value"], "Present");
    assert_eq!(row(&scan, "journal.indexing")["value"], "Absent");
    assert_eq!(row(&scan, "package.pinta")["section"], "Other apps");
    assert_eq!(row(&scan, "package.omacut")["section"], "Preinstalls");
    assert!(!scan.to_string().contains("not-for-output"));
    assert_eq!(scan, home.scan());
    assert_eq!(
        fs::read_to_string(home.0.join(".config/omarchy/shell.json")).unwrap(),
        config
    );
    assert!(!home.0.join(".config/a-la-carchy").exists());
}

#[test]
fn uncertain_probes_are_not_reported_as_absent() {
    let home = Home::new();
    home.put(
        ".config/omarchy/shell.json",
        r#"{"disabledPlugins":[],"disabledPlugins":[]}"#,
    );
    symlink("missing", home.0.join(".local")).unwrap();
    let scan = home.scan();
    for id in [
        "clipboard.policy",
        "clipboard.history",
        "gtk.recents",
        "journal.recents",
    ] {
        assert_eq!(row(&scan, id)["value"], "Unknown", "{id}");
    }
    for arg in ["--apply", "--save", "--root", "--yes"] {
        let run = home.command().arg(arg).output().unwrap();
        assert_eq!(run.status.code(), Some(2));
        assert!(run.stdout.is_empty());
    }
}

#[test]
fn launcher_reference_matches_bytes_not_names_and_ignores_private_targets() {
    let home = Home::new();
    let stock = "[Desktop Entry]\nVersion=1.0\nName=ChatGPT\nExec=omarchy-launch-webapp https://chatgpt.com\nStartupWMClass=chrome-chatgpt.com__-Default\nTerminal=false\nType=Application\nIcon=chatgpt\nStartupNotify=true\n";
    let custom = stock.replace("chatgpt.com", "not-for-output.invalid");
    let apps = ".local/share/applications";
    home.put(&format!("{apps}/ChatGPT.desktop"), stock);
    home.put(&format!("{apps}/Spotify.desktop"), &custom);
    home.put(&format!("{apps}/Private Site.desktop"), &custom);
    home.put(&format!("{apps}/HEY.desktop.alc-hidden"), &custom);
    symlink("missing", home.0.join(apps).join("Zoom.desktop")).unwrap();
    let scan = home.scan();
    for (id, value) in [
        ("launcher.chatgpt", "Matches stock"),
        ("launcher.spotify", "Different"),
        ("launcher.hey", "Set aside"),
        ("launcher.zoom", "Unknown"),
        ("launcher.google-maps", "Absent"),
    ] {
        assert_eq!(row(&scan, id)["value"], value, "{id}");
    }
    assert!(!scan.to_string().contains("not-for-output"));
    assert!(!scan.to_string().contains("Private Site"));
    home.put(&format!("{apps}/HEY.desktop"), stock);
    assert_eq!(row(&home.scan(), "launcher.hey")["value"], "Conflict");
    assert_eq!(
        fs::read_to_string(home.0.join(apps).join("Spotify.desktop")).unwrap(),
        custom
    );
}

#[test]
fn folio_reports_saved_choices_without_guessing_effective_settings() {
    let home = Home::new();
    let path = ".config/folio/privacy.json";
    assert_eq!(row(&home.scan(), "folio.record")["value"], "Unknown");
    let choices = r#"{"recordRecents":false,"showRecents":true,"cacheThumbnails":true,"saveThumbnails":false,"rememberActivity":false}"#;
    home.put(path, choices);
    let scan = home.scan();
    for (id, value) in [
        ("folio.record", "Off"),
        ("folio.show", "On"),
        ("folio.save", "Off"),
        ("folio.reuse", "On"),
        ("folio.sorts", "Off"),
        ("folio.plugins", "Off"),
    ] {
        assert_eq!(row(&scan, id)["value"], value, "{id}");
    }
    assert_eq!(fs::read_to_string(home.0.join(path)).unwrap(), choices);
    for invalid in [
        r#"{"recordRecents":false,"showRecents":null}"#,
        r#"{"recordRecents":true,"recordRecents":false}"#,
        "[]",
    ] {
        home.put(path, invalid);
        assert_eq!(row(&home.scan(), "folio.record")["value"], "Unknown");
    }
    home.put(path, "{}");
    assert_eq!(row(&home.scan(), "folio.record")["value"], "Unset");
}
fn compare(home: &Home, bytes: &[u8]) -> Output {
    use std::io::Write;
    use std::process::Stdio;
    let mut child = home
        .command()
        .arg("--compare")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let _ = child.stdin.take().unwrap().write_all(bytes);
    child.wait_with_output().unwrap()
}

#[test]
fn comparison_keeps_the_original_baseline_and_marks_unverified_rows() {
    let home = Home::new();
    let mut old = home.scan();
    old["rows"].as_array_mut().unwrap().reverse();
    old["rows"][0]["label"] = "not-for-output".into();
    let baseline = old.to_string();
    home.put(
        ".config/omarchy/shell.json",
        r#"{"disabledPlugins":["omarchy.clipboard"]}"#,
    );
    let diff = report(compare(&home, baseline.as_bytes()));
    let clip = row(&diff, "clipboard.policy");
    assert_eq!(clip["value"], "Disabled");
    assert_eq!(clip["before"], "No config");
    assert_eq!(clip["change"], "Changed");
    assert_eq!(row(&diff, "folio.record")["change"], "Unverified");
    assert!(!diff.to_string().contains("not-for-output"));
    assert_eq!(diff, report(compare(&home, baseline.as_bytes())));
    let same = report(compare(&home, home.scan().to_string().as_bytes()));
    assert!(
        same["rows"]
            .as_array()
            .unwrap()
            .iter()
            .all(|r| r["change"] == "Unchanged" || r["change"] == "Unverified")
    );
    assert_eq!(row(&same, "clipboard.policy")["change"], "Unchanged");
    home.put(".config/omarchy/shell.json", "{");
    let diff = report(compare(&home, baseline.as_bytes()));
    assert_eq!(row(&diff, "clipboard.policy")["change"], "Unverified");
}

#[test]
fn different_catalog_does_not_turn_new_coverage_into_a_package_install() {
    let home = Home::new();
    let mut old = home.scan();
    old["catalog"] = "ac7ea1ea12feaaa77a281d6e1aa79fe29b60b258".into();
    let rows = old["rows"].as_array_mut().unwrap();
    let app = rows
        .iter_mut()
        .find(|r| r["id"] == "package.omacut")
        .unwrap();
    app["id"] = "package.former-editor".into();
    app["value"] = "Installed".into();
    let diff = report(compare(&home, old.to_string().as_bytes()));
    assert_eq!(diff["previousCatalog"], old["catalog"]);
    assert_eq!(diff["retired"], 1);
    assert_eq!(row(&diff, "package.omacut")["change"], "New check");
    assert!(row(&diff, "package.omacut").get("before").is_none());
}

#[test]
fn comparison_rejects_incompatible_or_partial_snapshots_before_output() {
    let home = Home::new();
    let ok = home.scan();
    let mut partial = ok.clone();
    partial["rows"].as_array_mut().unwrap().pop();
    let mut duplicate = ok.clone();
    duplicate["rows"][1] = ok["rows"][0].clone();
    let mut wrong = ok.clone();
    wrong["schema"] = 2.into();
    let mut state = ok.clone();
    state["rows"][0]["value"] = "not-for-output".into();
    let mut extra = ok.clone();
    extra["apply"] = true.into();
    for bytes in [
        partial.to_string(),
        duplicate.to_string(),
        wrong.to_string(),
        state.to_string(),
        extra.to_string(),
        "[]".into(),
        format!("{}{}", ok, " ".repeat(65537)),
        ok.to_string().replacen('{', "{\"schema\":1,", 1),
    ] {
        let run = compare(&home, bytes.as_bytes());
        assert_eq!(run.status.code(), Some(1));
        assert!(run.stdout.is_empty());
        assert!(!String::from_utf8_lossy(&run.stderr).contains("not-for-output"));
    }
}
#[test]
fn absent_journals_do_not_suggest_recovery() {
    let home = Home::new();
    let snapshot = home.scan();
    for id in ["journal.recents", "journal.indexing", "journal.thumbnails"] {
        let detail = row(&snapshot, id)["detail"].as_str().unwrap();
        assert!(detail.contains("No journal"), "{id}: {detail}");
        assert!(!detail.contains("plan restore"));
    }
}

#[test]
fn help_distinguishes_folio_support() {
    let help = Command::new(env!("CARGO_BIN_EXE_a-la-carchy"))
        .arg("--help")
        .output()
        .unwrap();
    let text = String::from_utf8(help.stdout).unwrap();
    assert!(text.contains("review --compare"));
    assert!(text.contains("legacy Folio"));
}
