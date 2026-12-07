"""Read-only registration check; runner supplies synthetic /usr/share mounts."""
import stat
import subprocess
import sys
from pathlib import Path

exe = Path(sys.argv[1])
registration = 'fcoeoabgfenejglbffodgkkbkcdhcgfn.json'
one_password = 'aeblfdkhhhdcdjpifhhbdiojplfjncoa.json'
chrome = Path('/usr/share/google-chrome/extensions') / registration
chromium = Path('/usr/share/chromium/extensions') / registration
edge = Path('/usr/share/microsoft-edge/extensions') / registration
marker = b'synthetic-registration-not-for-display\n'
password_paths = (chrome.with_name(one_password), chromium.with_name(one_password))


def snapshot(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    meta = (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    if stat.S_ISLNK(info.st_mode):
        return meta, path.readlink()
    assert stat.S_ISREG(info.st_mode), path
    return meta, path.read_bytes()


paths = (chrome, chromium, edge, *password_paths)
before = [snapshot(path) for path in paths]
assert before[0] is not None and stat.S_ISLNK(before[0][0][2]) and not chrome.exists()
assert before[1] is not None and before[1][1] == marker and before[2] is None
assert all(row is not None and row[1] == marker for row in before[3:])
run = subprocess.run([str(exe), 'scan', '--details'], capture_output=True, timeout=10)
assert run.returncode == 0, run
assert marker.strip() not in run.stdout and marker.strip() not in run.stderr
out = run.stdout.decode()
for expected in (
    'Unknown Claude external extension registration (Chrome): could not check safely',
    'Review  Claude external extension registration (Chromium / Brave): present at the checked location',
    'Absent  Claude external extension registration (Edge): not found at the checked location',
    'Review  1Password extension registration (Chrome): present at the checked location',
    'Review  1Password extension registration (Chromium / Brave): present at the checked location',
    'Registration presence does not establish browser installation, activation, or data access.',
    'Unknown registrations are inconclusive even when package inventory succeeds.',
):
    assert expected in out, f'missing {expected!r}'
assert [snapshot(path) for path in paths] == before
print('Fixture: all five registrations classified; no content shown and paths intact')
