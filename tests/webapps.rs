use std::fs;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT_DIR: AtomicUsize = AtomicUsize::new(0);
const WEB: &str = "[Desktop Entry]\nName=Example\nExec=omarchy-launch-webapp https://private.invalid/example\nType=Application\nTerminal=false\n";
const NATIVE: &str = "[Desktop Entry]\nName=Native\nExec=local-app omarchy-launch-webapp\nType=Application\nTerminal=false\n";

struct Home(PathBuf);

impl Home {
    fn new() -> Self {
        let path = std::env::temp_dir().canonicalize().unwrap().join(format!(
            "alc-webapps-{}-{}",
            std::process::id(),
            NEXT_DIR.fetch_add(1, Ordering::SeqCst)
        ));
        fs::create_dir(&path).unwrap();
        let home = Self(path);
        fs::create_dir_all(home.apps()).unwrap();
        home
    }

    fn apps(&self) -> PathBuf {
        self.0.join(".local/share/applications")
    }

    fn call(&self, args: &[&str]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_a-la-carchy"))
            .args(args)
            .env("HOME", &self.0)
            .env_remove("XDG_DATA_HOME")
            .output()
            .unwrap()
    }

    fn put(&self, file: &str, contents: &str) {
        fs::write(self.apps().join(file), contents).unwrap();
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn stdout(run: Output) -> String {
    assert!(
        run.status.success(),
        "{}",
        String::from_utf8_lossy(&run.stderr)
    );
    assert!(run.stderr.is_empty());
    String::from_utf8(run.stdout).unwrap()
}

#[test]
fn first_release_refuses_launcher_move_commands() {
    let home = Home::new();
    home.put("Example Site.desktop", WEB);
    home.put("Set Aside.desktop.alc-hidden", WEB);
    let cases: &[&[&str]] = &[
        &["webapps", "plan", "hide", "Example Site"],
        &["webapps", "plan", "restore", "Set Aside"],
        &["webapps", "hide", "Example Site"],
        &["webapps", "restore", "Set Aside"],
    ];
    for args in cases {
        let run = home.call(args);
        assert_eq!(run.status.code(), Some(2), "{args:?} must not offer a move");
        assert!(run.stdout.is_empty(), "{args:?}");
        let error = String::from_utf8(run.stderr).unwrap();
        assert!(error.contains("Launcher listing is read-only in this release."));
        assert!(!error.contains("private.invalid"));
    }
    for name in ["Example Site.desktop", "Set Aside.desktop.alc-hidden"] {
        assert_eq!(fs::read(home.apps().join(name)).unwrap(), WEB.as_bytes());
    }
    assert_eq!(fs::read_dir(home.apps()).unwrap().count(), 2);
    let list = stdout(home.call(&["webapps"]));
    assert!(list.contains("Available  Example Site"));
    assert!(list.contains("Set aside  Set Aside"));
    assert!(!list.contains("private.invalid"));
}

#[test]
fn inventory_recognizes_web_launchers_without_revealing_urls() {
    let home = Home::new();
    home.put("Example Site.desktop", WEB);
    home.put("Native.desktop", NATIVE);
    let list = stdout(home.call(&["webapps"]));
    assert!(list.contains("Available  Example Site"));
    assert!(!list.contains("Native"));
    assert!(!list.contains("private.invalid"));

    assert_eq!(
        fs::read(home.apps().join("Example Site.desktop")).unwrap(),
        WEB.as_bytes()
    );
    assert!(!home.apps().join("Example Site.desktop.alc-hidden").exists());
}

#[test]
fn inventory_omits_ambiguous_or_inactive_entries() {
    let home = Home::new();
    home.put(
        "Quoted.desktop",
        &WEB.replace(
            "https://private.invalid/example",
            "\"HTTPS://private.invalid/example\"",
        ),
    );
    home.put("Duplicate.desktop", &format!("{WEB}Exec = local-app\n"));
    home.put("Hidden.desktop", &format!("{WEB}Hidden=true\n"));
    home.put("DBus.desktop", &format!("{WEB}DBusActivatable=true\n"));
    home.put(
        "OtherGroup.desktop",
        &format!("{NATIVE}\n[Desktop Action example]\nExec=omarchy-launch-webapp https://private.invalid/example\n"),
    );
    let list = stdout(home.call(&["webapps"]));
    assert!(list.contains("Available  Quoted"));
    for name in ["Duplicate", "Hidden", "DBus", "OtherGroup"] {
        assert!(!list.contains(name), "{name} appeared in the list");
    }
}

#[test]
fn inventory_requires_one_unambiguous_web_url_argument() {
    let home = Home::new();
    home.put(
        "Escaped.desktop",
        &WEB.replace(
            "https://private.invalid/example",
            r#""https://private.invalid/a\\"b\\$c\\`d\\\\e?x=%%22&y=1""#,
        ),
    );
    home.put("Unquoted.desktop", WEB);
    home.put(
        "LiteralPercent.desktop",
        &WEB.replace(
            "https://private.invalid/example",
            "https://private.invalid/a%%20b",
        ),
    );
    home.put(
        "Handler.desktop",
        &WEB.replace(
            "omarchy-launch-webapp https://private.invalid/example",
            "omarchy-webapp-handler-hey %u",
        ),
    );
    let invalid = [
        r#"https://private.invalid/a"b"#,
        r#"https://private.invalid/a""#,
        r#""https://private.invalid/a"b""#,
        r#""https://private.invalid/a""b""#,
        r#""https://private.invalid/a\"b""#,
        r#""https://private.invalid/a\\"#,
        r#""https://private.invalid/a" --other"#,
        "https://private.invalid/a https://private.invalid/b",
        "https://private.invalid/a%u",
        "https://private.invalid/a%20b",
        r#""https://private.invalid/a%""#,
    ];
    let mut cases = Vec::new();
    for (i, argument) in invalid.iter().enumerate() {
        let contents = WEB.replace("https://private.invalid/example", argument);
        for (state, suffix) in [("active", ".desktop"), ("aside", ".desktop.alc-hidden")] {
            let name = format!("Malformed-{i}-{state}");
            let filename = format!("{name}{suffix}");
            home.put(&filename, &contents);
            cases.push((name, filename, contents.clone()));
        }
    }
    let list = stdout(home.call(&["webapps"]));
    for name in ["Escaped", "Unquoted", "LiteralPercent", "Handler"] {
        assert!(
            list.contains(&format!("Available  {name}")),
            "{name} missing"
        );
    }
    assert!(!list.contains("private.invalid"), "launcher URL exposed");
    for (name, filename, contents) in cases {
        assert!(!list.contains(&name), "{name} was listed");
        assert_eq!(
            fs::read(home.apps().join(filename)).unwrap(),
            contents.as_bytes()
        );
    }
}

#[test]
fn inventory_omits_linked_entries_and_reports_conflicts() {
    let home = Home::new();
    home.put("Example.desktop", WEB);
    home.put("Native.desktop", NATIVE);
    symlink(
        Path::new("Example.desktop"),
        home.apps().join("Alias.desktop"),
    )
    .unwrap();
    home.put("Example.desktop.alc-hidden", WEB);
    let list = stdout(home.call(&["webapps"]));
    assert!(
        list.lines().any(|row| row == "  Conflict   Example"),
        "{list}"
    );
    assert!(!list.contains("Alias"));
    assert!(!list.contains("Native"));
    assert!(!list.contains("private.invalid"));
    assert_eq!(
        fs::read_link(home.apps().join("Alias.desktop")).unwrap(),
        Path::new("Example.desktop")
    );
    assert_eq!(
        fs::read(home.apps().join("Example.desktop.alc-hidden")).unwrap(),
        WEB.as_bytes()
    );
}
