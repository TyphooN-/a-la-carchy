//! Admission for a write to the standard Omarchy user's dconf session.
use crate::localfs;
use crate::privacy_journal::{Error, Scope};
use rustix::fd::OwnedFd;
use rustix::fs::{self, AtFlags, FileType, Mode, OFlags, Stat};
use std::env;
use std::path::{Path, PathBuf};
use std::process::Command;

const DESKTOP: &str = "Hyprland";
const LAYOUT: Error = Error(
    "This action requires your account HOME and the standard Omarchy desktop configuration. Nothing changed.",
);
const BUS: Error = Error("Cannot verify the standard local session bus. Nothing changed.");
const HANDLER: Error =
    Error("This action requires Nautilus as the default folder handler. Nothing changed.");

pub(crate) struct DesktopSession {
    runtime: PathBuf,
    address: String,
    directory: OwnedFd,
    socket: OwnedFd,
    socket_version: Stat,
    home: OwnedFd,
    config: OwnedFd,
}

impl DesktopSession {
    pub(crate) fn open(scope: &Scope) -> Result<Self, Error> {
        if scope.config_root() != Path::new(".config")
            || !crate::audit::uses_default_data_dirs()
            || env::var_os("XDG_CONFIG_DIRS").is_some_and(|v| !v.is_empty() && v != "/etc/xdg")
            || crate::audit::data_home().as_deref() != Some(&scope.home().join(".local/share"))
        {
            return Err(LAYOUT);
        }
        if env::var_os("XDG_CURRENT_DESKTOP").as_deref() != Some(DESKTOP.as_ref()) {
            return Err(LAYOUT);
        }
        let uid = scope.uid.to_string();
        let mut lookup = crate::native::query("/usr/bin/getent");
        lookup
            .args(["-s", "files", "passwd", &uid])
            .current_dir("/");
        let account = crate::native::read(lookup, 1024).map_err(|_| LAYOUT)?;
        let text = account
            .strip_suffix('\n')
            .filter(|s| !s.contains('\n'))
            .ok_or(LAYOUT)?;
        let fields: Vec<&str> = text.split(':').collect();
        if !matches!(fields.as_slice(), [_, _, number, _, _, home, _]
            if *number == uid && Path::new(home) == scope.home())
        {
            return Err(LAYOUT);
        }
        // dconf's service runs outside the child process environment. Do not
        // use a forwarded address, an alternate runtime, or a different HOME.
        let runtime = PathBuf::from(format!("/run/user/{uid}"));
        let address = format!("unix:path=/run/user/{uid}/bus");
        if env::var_os("XDG_RUNTIME_DIR").as_deref() != Some(runtime.as_os_str())
            || env::var_os("DBUS_SESSION_BUS_ADDRESS")
                .is_some_and(|v| !v.is_empty() && v != address.as_str())
        {
            return Err(BUS);
        }
        let directory = localfs::open_owned_dir(&runtime, scope.uid).map_err(|_| BUS)?;
        if fs::fstat(&directory).map_err(|_| BUS)?.st_mode & 0o077 != 0 {
            return Err(BUS);
        }
        let socket = fs::openat(
            &directory,
            "bus",
            OFlags::PATH | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        )
        .map_err(|_| BUS)?;
        let socket_version = fs::fstat(&socket).map_err(|_| BUS)?;
        if FileType::from_raw_mode(socket_version.st_mode) != FileType::Socket
            || socket_version.st_uid != scope.uid
            || socket_version.st_nlink != 1
        {
            return Err(BUS);
        }
        let home = localfs::open_owned_dir(scope.home(), scope.uid).map_err(|_| LAYOUT)?;
        let config = localfs::owned_below(&home, scope.config_root(), scope.uid)
            .map_err(|_| LAYOUT)?
            .ok_or(LAYOUT)?;
        let session = Self {
            runtime,
            address,
            directory,
            socket,
            socket_version,
            home,
            config,
        };
        session.require_current(scope)?;
        Ok(session)
    }

    pub(crate) fn require_current(&self, scope: &Scope) -> Result<(), Error> {
        let dir = owned_stat(&self.runtime, scope.uid, BUS)?;
        if dir.st_mode & 0o077 != 0
            || !localfs::same_inode(&dir, &fs::fstat(&self.directory).map_err(|_| BUS)?)
            || !localfs::same_version(
                &self.socket_version,
                &fs::fstat(&self.socket).map_err(|_| BUS)?,
            )
            || !localfs::same_version(
                &self.socket_version,
                &fs::statat(&self.directory, "bus", AtFlags::SYMLINK_NOFOLLOW).map_err(|_| BUS)?,
            )
        {
            return Err(BUS);
        }
        if !localfs::same_inode(
            &fs::fstat(&self.home).map_err(|_| LAYOUT)?,
            &owned_stat(scope.home(), scope.uid, LAYOUT)?,
        ) || !localfs::same_inode(
            &fs::fstat(&self.config).map_err(|_| LAYOUT)?,
            &owned_stat(&scope.home().join(scope.config_root()), scope.uid, LAYOUT)?,
        ) {
            return Err(LAYOUT);
        }
        Ok(())
    }

    pub(crate) fn require_nautilus(&self, scope: &Scope) -> Result<(), Error> {
        let mut cmd = Self::command(scope, "/usr/bin/xdg-mime");
        // Generic XDG lookup retains the Hyprland-specific mimeapps list, but
        // does not try X11 or desktop-specific query backends.
        cmd.env("DE", "generic")
            .env("XDG_CURRENT_DESKTOP", DESKTOP)
            .args(["query", "default", "inode/directory"]);
        if crate::native::read(cmd, 64).map_err(|_| HANDLER)? != "org.gnome.Nautilus.desktop\n" {
            return Err(HANDLER);
        }
        Ok(())
    }

    pub(crate) fn create_config_child(
        &self,
        scope: &Scope,
        name: &str,
        bad: Error,
    ) -> Result<OwnedFd, Error> {
        let relative = Path::new(name);
        if relative.file_name() != Some(relative.as_os_str()) {
            return Err(bad);
        }
        self.require_current(scope).map_err(|_| bad)?;
        // Do not adopt a directory created after the preview.
        fs::mkdirat(&self.config, name, Mode::RUSR | Mode::WUSR | Mode::XUSR).map_err(|_| bad)?;
        fs::fsync(&self.config).map_err(|_| bad)?;
        localfs::owned_below(&self.config, relative, scope.uid)
            .map_err(|_| bad)?
            .ok_or(bad)
    }

    pub(crate) fn gsettings_write(&self, scope: &Scope) -> Command {
        let mut cmd = Self::command(scope, "/usr/bin/gsettings");
        cmd.env("XDG_RUNTIME_DIR", &self.runtime)
            .env("DBUS_SESSION_BUS_ADDRESS", &self.address)
            .env("GSETTINGS_BACKEND", "dconf");
        cmd
    }

    fn command(scope: &Scope, program: &str) -> Command {
        let mut cmd = crate::native::query(program);
        cmd.current_dir("/")
            .env("HOME", scope.home())
            .env("XDG_CONFIG_HOME", scope.home().join(scope.config_root()));
        cmd
    }
}

fn owned_stat(path: &Path, uid: u32, bad: Error) -> Result<Stat, Error> {
    let fd = localfs::open_owned_dir(path, uid).map_err(|_| bad)?;
    fs::fstat(fd).map_err(|_| bad)
}
