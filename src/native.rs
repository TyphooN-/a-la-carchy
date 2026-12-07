//! Fixed native dependencies with bounded output and no inherited environment.
use std::io::{self, Read};
use std::process::{Command, Stdio};

pub fn clean(program: &str) -> Command {
    let mut command = Command::new(program);
    command
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("LC_ALL", "C");
    command
}

pub fn query(program: &str) -> Command {
    let mut command = clean("/usr/bin/timeout");
    command.args(["--kill-after=1s", "8s", program]);
    command
}

pub fn read(mut command: Command, output_limit: u64) -> io::Result<String> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    let mut bytes = Vec::new();
    let read = child
        .stdout
        .take()
        .map(|stdout| stdout.take(output_limit + 1).read_to_end(&mut bytes));
    if !matches!(read, Some(Ok(_))) || bytes.len() as u64 > output_limit {
        // The timeout wrapper manages its own process group. Wait for it so an
        // oversized result cannot leave an unsupervised native child behind.
        let _ = child.wait();
        return Err(io::Error::other(
            "Could not read bounded native command output",
        ));
    }
    if !child.wait()?.success() {
        return Err(io::Error::other("Native command failed or timed out"));
    }
    String::from_utf8(bytes).map_err(|_| io::Error::other("Native command returned invalid UTF-8"))
}
