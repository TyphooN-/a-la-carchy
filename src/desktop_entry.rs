//! Extract the unlocalized Exec for a bounded, ordinary application entry.

pub fn nonterminal_exec(bytes: &[u8]) -> Option<&str> {
    let text = std::str::from_utf8(bytes).ok()?;
    if text.as_bytes().contains(&0) {
        return None;
    }
    let (mut in_entry, mut entry_seen) = (false, false);
    let (mut exec, mut kind, mut terminal) = (None, None, None);
    let (mut hidden, mut no_display, mut dbus) = (None, None, None);
    for line in text.lines().map(str::trim_ascii) {
        if line.starts_with('[') {
            in_entry = line == "[Desktop Entry]";
            if in_entry && std::mem::replace(&mut entry_seen, true) {
                return None;
            }
        } else if in_entry && !line.starts_with('#') {
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let slot = match key.trim_ascii_end() {
                "Exec" => &mut exec,
                "Type" => &mut kind,
                "Terminal" => &mut terminal,
                "Hidden" => &mut hidden,
                "NoDisplay" => &mut no_display,
                "DBusActivatable" => &mut dbus,
                _ => continue,
            };
            if slot.replace(value.trim_ascii_start()).is_some() {
                return None;
            }
        }
    }
    if kind != Some("Application")
        || terminal != Some("false")
        || [hidden, no_display, dbus]
            .into_iter()
            .flatten()
            .any(|value| value != "false")
    {
        return None;
    }
    exec
}
