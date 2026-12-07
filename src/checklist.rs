//! The terminal editor stages intent; only the plain-text batch can apply it.
use crate::batch::Batch;
use crate::profile::{Choices, Id, Store};
use crate::{Failure, audit, packages, webapps};
use rustix::event::{PollFd, PollFlags, Timespec, poll};
use rustix::fd::{AsFd, BorrowedFd};
use rustix::termios::{OptionalActions, Termios, tcgetattr, tcgetwinsize, tcsetattr};
use std::fmt::Write as _;
use std::io::{self, Write};

const ENTER: &[u8] = b"\x1b[?1049h\x1b[?25l\x1b[?2004h";
const LEAVE: &[u8] = b"\x1b[?2004l\x1b[?25h\x1b[?1049l";
const CLEAR: &str = "\x1b[2J\x1b[H";
const GROUPS: [&str; Id::CATEGORIES.len() + 1] =
    ["Apps", "Recording", "Cleanup", "Desktop", "Launchers"];
const LAUNCHERS: usize = GROUPS.len() - 1;

fn shows_choices((width, height): (usize, usize)) -> bool {
    width >= 20 && height >= 6
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Key {
    Previous,
    Next,
    Up,
    Down,
    Toggle,
    Save,
    Review,
    Details,
    Quit,
}

#[derive(Default)]
enum Decode {
    #[default]
    Plain,
    Escape,
    Csi {
        bytes: [u8; 3],
        len: usize,
    },
    Ss3,
    Paste(usize),
    Report(bool),
}

impl Decode {
    fn key(&mut self, byte: u8) -> Option<Key> {
        use Key::*;
        const PASTE_END: &[u8] = b"\x1b[201~";
        let arrow = || match byte {
            b'A' => Some(Up),
            b'B' => Some(Down),
            b'C' => Some(Next),
            b'D' => Some(Previous),
            _ => None,
        };
        match std::mem::take(self) {
            Self::Plain => match byte {
                b'\t' => Some(Next),
                b' ' => Some(Toggle),
                b's' | b'S' => Some(Save),
                b'a' | b'A' => Some(Review),
                b'd' | b'D' => Some(Details),
                b'q' | b'Q' | 3 | 4 => Some(Quit),
                27 => {
                    *self = Self::Escape;
                    None
                }
                _ => None,
            },
            Self::Escape => {
                *self = match byte {
                    b'[' => Self::Csi {
                        bytes: [0; 3],
                        len: 0,
                    },
                    b'O' => Self::Ss3,
                    b']' | b'P' | b'^' | b'_' | b'X' => Self::Report(false),
                    27 => Self::Escape,
                    _ => Self::Plain,
                };
                None
            }
            Self::Csi { mut bytes, len } => {
                if (0x40..=0x7e).contains(&byte) {
                    if len == 3 && bytes == *b"200" && byte == b'~' {
                        *self = Self::Paste(0);
                    }
                    if len == 0 && byte == b'Z' {
                        Some(Previous)
                    } else if len == 0 {
                        arrow()
                    } else {
                        None
                    }
                } else {
                    if len < bytes.len() {
                        bytes[len] = byte;
                    }
                    *self = if byte == 27 {
                        Self::Escape
                    } else {
                        Self::Csi {
                            bytes,
                            len: (len + 1).min(4),
                        }
                    };
                    None
                }
            }
            Self::Ss3 => arrow(),
            Self::Paste(n) => {
                let n = if byte == PASTE_END[n] {
                    n + 1
                } else {
                    usize::from(byte == 27)
                };
                if n < PASTE_END.len() {
                    *self = Self::Paste(n);
                }
                None
            }
            Self::Report(escape) => {
                if byte != 7 && !(escape && byte == b'\\') {
                    *self = Self::Report(byte == 27);
                }
                None
            }
        }
    }
}

struct Screen<'screen, W: Write> {
    fd: BorrowedFd<'screen>,
    out: &'screen mut W,
    original: Termios,
    active: bool,
}

impl<'screen, W: Write> Screen<'screen, W> {
    fn enter(fd: BorrowedFd<'screen>, out: &'screen mut W) -> io::Result<Self> {
        let original = tcgetattr(fd)?;
        let mut raw = original.clone();
        raw.make_raw();
        tcsetattr(fd, OptionalActions::Flush, &raw)?;
        let screen = Self {
            fd,
            out,
            original,
            active: true,
        };
        screen.out.write_all(ENTER)?;
        screen.out.flush()?;
        Ok(screen)
    }

    fn close(&mut self) -> io::Result<()> {
        if self.active {
            // Discard keystrokes queued in the editor before asking for consent.
            tcsetattr(self.fd, OptionalActions::Flush, &self.original)?;
            self.out.write_all(LEAVE)?;
            self.out.flush()?;
            self.active = false;
        }
        Ok(())
    }

    fn viewport(&self) -> (usize, usize) {
        let (columns, rows) = match tcgetwinsize(self.fd) {
            Ok(size) if size.ws_col > 0 && size.ws_row > 0 => {
                (usize::from(size.ws_col), usize::from(size.ws_row))
            }
            _ => (80, 24),
        };
        (columns.saturating_sub(1).min(160), rows)
    }

    fn select(
        &mut self,
        menu: &mut Menu,
        choices: &mut Choices,
        store: &mut Store,
    ) -> io::Result<Key> {
        const RESIZE_POLL: Timespec = Timespec {
            tv_sec: 0,
            tv_nsec: 250_000_000,
        };
        let mut decoder = Decode::default();
        let mut size = (0, 0);
        let mut redraw = true;
        loop {
            let current = self.viewport();
            if redraw || current != size {
                size = current;
                self.out.write_all(menu.render(choices, size).as_bytes())?;
                self.out.flush()?;
                redraw = false;
            }
            let mut fd = [PollFd::new(&self.fd, PollFlags::IN)];
            match poll(&mut fd, Some(&RESIZE_POLL)) {
                Ok(0) | Err(rustix::io::Errno::INTR) => continue,
                Err(err) => return Err(err.into()),
                Ok(_) => {}
            }
            if !fd[0].revents().contains(PollFlags::IN) {
                return Ok(Key::Quit);
            }
            let mut byte = [0];
            match rustix::io::read(self.fd, &mut byte) {
                Ok(0) => return Ok(Key::Quit),
                Ok(_) => {}
                Err(rustix::io::Errno::INTR) => continue,
                Err(err) => return Err(err.into()),
            }
            let Some(key) = decoder.key(byte[0]) else {
                continue;
            };
            // A resize can arrive while poll waits. Require choices to be
            // visible in both the last drawn frame and the current viewport.
            if key != Key::Quit && (!shows_choices(size) || !shows_choices(self.viewport())) {
                continue;
            }
            menu.notice.clear();
            match key {
                Key::Quit | Key::Review | Key::Details => return Ok(key),
                Key::Save => match store.save(choices) {
                    Ok(()) => menu.notice = "Saved selections.json. Nothing applied.".into(),
                    Err(error) => menu.notice = error.to_string(),
                },
                _ => menu.edit(choices, key),
            }
            redraw = true;
        }
    }
}

impl<W: Write> Drop for Screen<'_, W> {
    fn drop(&mut self) {
        if self.active {
            let _ = tcsetattr(self.fd, OptionalActions::Flush, &self.original);
            let _ = self.out.write_all(LEAVE);
            let _ = self.out.flush();
        }
    }
}

struct Menu {
    group: usize,
    focus: [usize; GROUPS.len()],
    launchers: Vec<(String, webapps::State)>,
    launcher_status: &'static str,
    notice: String,
}

impl Menu {
    fn new() -> Self {
        let (launchers, launcher_status) = match webapps::Launchers::open() {
            Ok(Some(apps)) => match apps.list() {
                Ok(values) => (values, "No supported user launchers found."),
                Err(_) => (
                    Vec::new(),
                    "Could not inspect launchers. Try: a-la-carchy webapps",
                ),
            },
            Ok(None) => (Vec::new(), "No supported user launcher directory found."),
            Err(_) => (
                Vec::new(),
                "Unsafe launcher location. Try: a-la-carchy webapps",
            ),
        };
        Self {
            group: 0,
            focus: [0; GROUPS.len()],
            launchers,
            launcher_status,
            notice: String::new(),
        }
    }

    fn len(&self) -> usize {
        if self.group == LAUNCHERS {
            self.launchers.len()
        } else {
            Id::CATEGORIES[self.group].len()
        }
    }

    fn edit(&mut self, choices: &mut Choices, key: Key) {
        match key {
            Key::Previous => self.group = (self.group + GROUPS.len() - 1) % GROUPS.len(),
            Key::Next => self.group = (self.group + 1) % GROUPS.len(),
            Key::Up => self.focus[self.group] = self.focus[self.group].saturating_sub(1),
            Key::Down => {
                self.focus[self.group] =
                    (self.focus[self.group] + 1).min(self.len().saturating_sub(1))
            }
            Key::Toggle if self.group < LAUNCHERS => {
                choices.toggle(Id::CATEGORIES[self.group][self.focus[self.group]]);
            }
            Key::Toggle => {
                self.notice = webapps::READ_ONLY.into();
            }
            _ => {}
        }
    }

    fn render(&self, choices: &Choices, size: (usize, usize)) -> String {
        let (width, height) = size;
        let mut out = String::from(CLEAR);
        if !shows_choices(size) {
            out.push_str(
                "Resize terminal or Q to quit"
                    .get(..width.min(28))
                    .unwrap_or("Q"),
            );
            return out;
        }
        let focused = self.focus[self.group];
        let group = GROUPS[self.group];
        let mut lines = vec![format!("A La Carchy | {} selected", choices.count())];
        let tabs = GROUPS
            .iter()
            .map(|name| {
                if *name == group {
                    format!("[{name}]")
                } else {
                    (*name).to_owned()
                }
            })
            .collect::<Vec<_>>()
            .join("  ");
        lines.push(if tabs.len() <= width {
            tabs
        } else {
            format!("{} / {}  {group}", self.group + 1, GROUPS.len())
        });
        let room = height.saturating_sub(7).max(1);
        if self.len() == 0 {
            lines.push(self.launcher_status.into());
        } else {
            let start = focused.saturating_sub(room - 1);
            for index in start..self.len().min(start + room) {
                let cursor = if index == focused { '>' } else { ' ' };
                if self.group == LAUNCHERS {
                    let (name, state) = &self.launchers[index];
                    lines.push(format!("{cursor} {}  {name}", state.label()));
                } else {
                    let id = Id::CATEGORIES[self.group][index];
                    let mark = if choices.enabled(id) { 'X' } else { ' ' };
                    lines.push(format!("{cursor} [{mark}] {}", id.label()));
                }
            }
            if self.len() > room {
                lines.push(format!("Item {} / {}", focused + 1, self.len()));
            }
        }
        if height >= 8 {
            lines.push(String::new());
        }
        if !self.notice.is_empty() {
            lines.push(self.notice.clone());
        } else if height >= 7 {
            lines.push("Nothing runs until you review and confirm.".into());
        }
        if width >= 66 {
            lines.push(if self.group == LAUNCHERS {
                "Up/Down Move  Tab Category  Read-only  S Save  A Review  Q Quit".into()
            } else {
                "Up/Down Move  Tab Category  Space Toggle  S Save  A Review  Q Quit".into()
            });
            lines.push("D Details (read-only)".into());
        } else {
            lines.push(if self.group == LAUNCHERS {
                "Read-only | A Review".into()
            } else {
                "Space Toggle | A Review".into()
            });
            if height >= 7 {
                lines.push("Tab Next | S Save | Q Quit | D Details".into());
            }
        }
        for (i, line) in lines.into_iter().take(height).enumerate() {
            if i != 0 {
                out.push_str("\r\n");
            }
            let mut text = line.chars();
            let visible: String = text.by_ref().take(width).collect();
            if text.next().is_some() {
                let mut visible = visible;
                visible.truncate(visible.char_indices().last().map_or(0, |(i, _)| i));
                let _ = write!(out, "{visible}~");
            } else {
                out.push_str(&visible);
            }
        }
        out
    }
}

pub(crate) fn run(out: &mut impl Write, pm: &impl packages::PackageIo) -> Result<u8, Failure> {
    crate::safe_apply()?;
    let stdin = io::stdin();
    let fd = stdin.as_fd();
    let (mut store, mut choices) = Store::open()?;
    let mut menu = Menu::new();
    loop {
        let mut screen = Screen::enter(fd, out)?;
        let key = screen.select(&mut menu, &mut choices, &mut store)?;
        screen.close()?;
        drop(screen);
        let mut input = crate::terminal_line(fd);
        match key {
            Key::Quit => return Ok(0),
            Key::Review => match Batch::preview(out, &choices, pm) {
                Ok(plan) => match plan.finish(out, &mut store, &choices)? {
                    crate::DECLINED => menu.notice = "Cancelled. No batch actions ran.".into(),
                    status => return Ok(status),
                },
                Err(error) => {
                    writeln!(
                        out,
                        "\nCannot apply this selection: {error}\nNo batch actions ran."
                    )?;
                    crate::input(out, &mut input, "Press Enter to return to the checklist: ")?;
                    menu.notice = "Review blocked. Choices were not applied.".into();
                }
            },
            Key::Details => {
                audit::summary(out, pm.installed().as_ref().ok(), true)?;
                crate::input(out, &mut input, "Press Enter to return to the checklist: ")?;
            }
            _ => unreachable!(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decoder_handles_arrows_and_ignores_paste_and_control_replies() {
        let mut decoder = Decode::default();
        let bytes = b"\x1b[A\x1bOB\x1b[C\x1b[D\x1b[Z\x1b[1;2A\x1b]0;aSq\x07\x1b[200~aS q\nPURGE\x1b[201~\t aSq";
        assert_eq!(
            bytes
                .iter()
                .filter_map(|byte| decoder.key(*byte))
                .collect::<Vec<_>>(),
            [
                Key::Up,
                Key::Down,
                Key::Next,
                Key::Previous,
                Key::Previous,
                Key::Next,
                Key::Toggle,
                Key::Review,
                Key::Save,
                Key::Quit
            ]
        );
    }
}
