"""Only use this private updater while its corresponding native release is selected."""
import hashlib
import os
from pathlib import Path
import shutil
import sys


def command(bundle, base):
    if base:
        try:
            with open(base, 'rb') as binary:
                if hashlib.file_digest(binary, 'sha256').hexdigest() == (bundle / 'base.sha256').read_text().strip():
                    return [str(bundle / 'omarchy-agents-core'), 'usage', 'update']
        except OSError:
            pass
    print('Agents: native release changed; using stock updater until the local overlay is rebuilt', file=sys.stderr)
    return ['omarchy-agent-usage-update']


if __name__ == '__main__':
    argv = command(Path(__file__).resolve().parent, shutil.which('omarchy-agents-core')) + sys.argv[1:]
    os.execvp(argv[0], argv)
