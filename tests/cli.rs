use std::process::Command;

fn cli() -> Command {
    Command::new(env!("CARGO_BIN_EXE_a-la-carchy"))
}

#[test]
fn help_is_plain_and_explains_safe_entry_points() {
    let run = cli().arg("--help").output().unwrap();
    assert!(run.status.success());
    assert!(run.stderr.is_empty());
    assert!(!run.stdout.contains(&27));
    let out = String::from_utf8(run.stdout).unwrap();
    for phrase in [
        "scan [--details]",
        "plan keepassxc",
        "plan 1password",
        "List supported user web app launchers (read-only)",
        "recents plan stop",
        "recents stop ",
        "recents plan restore",
        "recents restore ",
        "recents check-folio",
        "thumbnails plan restore",
        "thumbnails restore ",
        "indexing review",
        "clipboard",
        "shortcut",
        "signal [plan] enable|restore",
    ] {
        assert!(out.contains(phrase), "help lacks {phrase}");
    }
    assert!(!out.contains("webapps plan "));
    assert!(!out.contains("webapps hide"));
    assert!(!out.contains("webapps restore"));
}

#[test]
fn passwords_guide_is_read_only_and_names_the_user_checks() {
    let run = cli().arg("passwords").output().unwrap();
    let out = String::from_utf8(run.stdout).unwrap();
    assert!(out.contains("Switch to KeePassXC"), "{out}");
    assert!(out.contains("does not copy your vault"), "{out}");
    assert!(out.contains("recovery access"), "{out}");
    assert!(out.contains("a-la-carchy shortcut"), "{out}");
    assert!(!out.contains("type VAULT READY"), "{out}");
    assert!(matches!(run.status.code(), Some(0 | 1)));

    let invalid = cli().args(["passwords", "--yes"]).output().unwrap();
    assert_eq!(invalid.status.code(), Some(2));
    assert!(invalid.stdout.is_empty());
}

#[test]
fn apply_refuses_piped_input_and_options_cannot_widen_scope() {
    let no_tty = cli().args(["apply", "1password"]).output().unwrap();
    assert_eq!(no_tty.status.code(), Some(1));
    assert!(no_tty.stdout.is_empty());
    assert!(
        String::from_utf8(no_tty.stderr)
            .unwrap()
            .contains("interactive terminal")
    );
    let invalid = cli()
        .args(["plan", "debloat", "hyprland"])
        .output()
        .unwrap();
    assert_eq!(invalid.status.code(), Some(2));
    assert!(invalid.stdout.is_empty());
}

#[test]
fn recents_controls_have_no_unconfirmed_mutation_or_override() {
    for args in [
        ["recents", "apply", "restore"],
        ["recents", "restore", "--yes"],
        ["recents", "stop", "--yes"],
        ["recents", "check-folio", "--root"],
    ] {
        let run = cli().args(args).output().unwrap();
        assert_eq!(run.status.code(), Some(2));
        assert!(run.stdout.is_empty());
        assert!(
            String::from_utf8(run.stderr)
                .unwrap()
                .contains("recents plan restore")
        );
    }
    for verb in ["stop", "restore"] {
        let no_tty = cli().args(["recents", verb]).output().unwrap();
        assert_eq!(no_tty.status.code(), Some(1));
        assert!(no_tty.stdout.is_empty());
        assert!(
            String::from_utf8(no_tty.stderr)
                .unwrap()
                .contains("interactive terminal")
        );
    }
}

#[test]
fn thumbnail_recovery_has_no_unconfirmed_mutation_or_override() {
    for args in [
        ["thumbnails", "apply", "restore"].as_slice(),
        &["thumbnails", "restore", "--yes"],
        &["thumbnails", "plan", "restore", "--root"],
    ] {
        let run = cli().args(args).output().unwrap();
        assert_eq!(run.status.code(), Some(2));
        assert!(run.stdout.is_empty());
        assert!(
            String::from_utf8(run.stderr)
                .unwrap()
                .contains("thumbnails plan restore")
        );
    }
}

#[test]
fn indexing_review_has_no_mutation_or_path_override() {
    for args in [
        ["indexing", "stop"].as_slice(),
        &["indexing", "restore"],
        &["indexing", "review", "--root"],
    ] {
        let run = cli().args(args).output().unwrap();
        assert_eq!(run.status.code(), Some(2));
        assert!(run.stdout.is_empty());
        assert!(
            String::from_utf8(run.stderr)
                .unwrap()
                .contains("indexing review")
        );
    }
}

#[test]
fn detailed_scan_follows_the_two_stock_clipboard_paths_without_showing_contents() {
    use std::{fs, os::unix::fs::symlink};

    let home = std::env::temp_dir().join(format!("alc-clipboard-{}", std::process::id()));
    fs::create_dir(&home).unwrap();
    let fixed = home.join(".local/state/omarchy");
    let state_home = home.join("other-state");
    let state = state_home.join("omarchy");
    let history = fixed.join("clipboard-history.json");
    let images = state.join("clipboard-images");
    fs::create_dir_all(&fixed).unwrap();
    fs::create_dir_all(&images).unwrap();
    let sentinel = "synthetic-private-entry-not-for-display";
    fs::write(&history, sentinel).unwrap();
    fs::write(state.join("clipboard-history.json"), sentinel).unwrap();

    let scan = || {
        let result = cli()
            .args(["scan", "--details"])
            .env("HOME", &home)
            .env("XDG_STATE_HOME", &state_home)
            .output()
            .unwrap();
        // The package DB may be unavailable in this sandbox. Details still run.
        assert!(matches!(result.status.code(), Some(0 | 1)));
        let out = String::from_utf8(result.stdout).unwrap();
        assert!(!out.contains(sentinel));
        assert!(!out.contains(&home.to_string_lossy().into_owned()));
        out
    };

    let out = scan();
    assert!(out.contains("Omarchy clipboard history file: present at the checked location"));
    assert!(out.contains("Omarchy clipboard image directory: present at the checked location"));

    fs::remove_file(&history).unwrap();
    fs::remove_dir(&images).unwrap();
    symlink(&fixed, &images).unwrap();
    let out = scan();
    assert!(
        out.contains("Absent  Omarchy clipboard history file: not found at the checked location")
    );
    assert!(out.contains("Unknown Omarchy clipboard image directory: could not check safely"));

    fs::remove_dir_all(&home).unwrap();
}

#[test]
fn clipboard_review_distinguishes_saved_policy_from_history_presence() {
    use std::{fs, os::unix::fs::symlink};

    let home = std::env::temp_dir().join(format!("alc-clipboard-policy-{}", std::process::id()));
    let config = home.join(".config/omarchy/shell.json");
    let alternative = home.join("xdg-config/omarchy/shell.json");
    let history = home.join(".local/state/omarchy/clipboard-history.json");
    for path in [&config, &alternative, &history] {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
    }
    let saved = br#"{"disabledPlugins":["omarchy.clipboard"],"other":"private-config-sentinel"}"#;
    let entry = b"private-history-sentinel";
    fs::write(&alternative, saved).unwrap();
    fs::write(&history, entry).unwrap();

    let review = |code, text: &str| {
        let run = cli()
            .arg("clipboard")
            .env("HOME", &home)
            .env_remove("XDG_STATE_HOME")
            .env("XDG_CONFIG_HOME", home.join("xdg-config"))
            .output()
            .unwrap();
        assert_eq!(run.status.code(), Some(code), "{:?}", run);
        assert!(run.stderr.is_empty());
        let out = String::from_utf8(run.stdout).unwrap();
        for phrase in [
            text,
            "not a live recorder check",
            "present at the checked location",
        ] {
            assert!(out.contains(phrase), "missing {phrase:?}: {out}");
        }
        assert!(!out.contains("private-config-sentinel"));
        assert!(!out.contains("private-history-sentinel"));
        assert!(!out.contains(home.to_str().unwrap()));
        assert_eq!(fs::read(&history).unwrap(), entry);
        out
    };

    assert!(
        review(0, "No saved shell configuration")
            .contains("omarchy plugin disable omarchy.clipboard")
    );
    assert!(!config.exists());
    fs::write(
        &config,
        br#"{"plugins":[],"disabledPlugins":["my.clipboard"]}"#,
    )
    .unwrap();
    review(0, "does not disable the stock clipboard plugin");
    fs::write(&config, saved).unwrap();
    review(0, "requests the stock clipboard plugin be disabled");
    assert_eq!(fs::read(&config).unwrap(), saved);

    for malformed in [
        br#"[[]]"#.as_slice(),
        br#"{"disabledPlugins":null}"#,
        br#"{"disabledPlugins":[],"disabledPlugins":["omarchy.clipboard"]}"#,
    ] {
        fs::write(&config, malformed).unwrap();
        review(1, "Cannot safely read the saved clipboard setting");
        assert_eq!(fs::read(&config).unwrap(), malformed);
    }
    fs::remove_file(&config).unwrap();
    symlink(&alternative, &config).unwrap();
    review(1, "Cannot safely read the saved clipboard setting");
    assert_eq!(fs::read_link(&config).unwrap(), alternative);
    assert_eq!(fs::read(alternative).unwrap(), saved);
    fs::remove_dir_all(home).unwrap();
}

#[test]
fn detailed_scan_distinguishes_legacy_journals_from_an_empty_state_dir() {
    use std::{fs, os::unix::fs::symlink};

    let home = std::env::temp_dir().join(format!("alc-recovery-{}", std::process::id()));
    let state = home.join("state");
    let privacy = state.join("a-la-carchy/privacy");
    fs::create_dir(&home).unwrap();
    fs::create_dir_all(&privacy).unwrap();
    let scan = || {
        let result = cli()
            .args(["scan", "--details"])
            .env("HOME", &home)
            .env("XDG_STATE_HOME", &state)
            .output()
            .unwrap();
        assert!(matches!(result.status.code(), Some(0 | 1)));
        String::from_utf8(result.stdout).unwrap()
    };
    let sentinel = b"synthetic original preferences not for display";
    let journal = privacy.join("recent.json");
    let thumbnails = privacy.join("thumbnails.json");
    let indexing = privacy.join("indexing.json");
    let empty = scan();
    fs::write(&journal, sentinel).unwrap();
    fs::write(&thumbnails, sentinel).unwrap();
    fs::write(&indexing, sentinel).unwrap();
    let present = scan();
    assert_eq!(fs::read(&journal).unwrap(), sentinel);
    assert_eq!(fs::read(&thumbnails).unwrap(), sentinel);
    assert_eq!(fs::read(&indexing).unwrap(), sentinel);
    fs::remove_file(&journal).unwrap();
    fs::remove_file(&thumbnails).unwrap();
    fs::remove_file(&indexing).unwrap();
    symlink("missing", &journal).unwrap();
    symlink("missing", &thumbnails).unwrap();
    symlink("missing", &indexing).unwrap();
    let unknown = scan();
    assert!(
        fs::symlink_metadata(&journal)
            .unwrap()
            .file_type()
            .is_symlink()
    );
    fs::remove_dir_all(home).unwrap();

    assert!(empty.contains("Absent  Legacy recent-files journal: not found"));
    assert!(!empty.contains("Keep unresolved journals"));
    assert!(!empty.contains("recents plan restore"));
    assert!(!empty.contains("thumbnails plan restore"));
    assert!(!empty.contains("indexing review"));
    assert!(present.contains("Review  Legacy recent-files journal: present"));
    assert!(present.contains("Keep unresolved journals"));
    assert!(present.contains("recents plan restore"));
    assert!(present.contains("Review  Legacy thumbnails journal: present"));
    assert!(present.contains("thumbnails plan restore"));
    assert!(present.contains("Review  Legacy indexing journal: present"));
    assert!(present.contains("Review: a-la-carchy indexing review"));
    assert!(!present.contains(std::str::from_utf8(sentinel).unwrap()));
    assert!(unknown.contains("Unknown Legacy recent-files journal: could not check safely"));
    assert!(unknown.contains("Unknown Legacy thumbnails journal: could not check safely"));
    assert!(unknown.contains("Unknown Legacy indexing journal: could not check safely"));
    assert!(!unknown.contains("thumbnails plan restore"));
    assert!(!unknown.contains("indexing review"));
    assert!(unknown.contains("Keep unresolved journals"));
}
