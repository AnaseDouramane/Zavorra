"""Take away what was made for a moment."""

from __future__ import annotations

import contextlib
import os
import shutil
import time
from pathlib import Path


def remove(folder: Path) -> None:
    """Take away a folder, also when a test has left folders in it where nobody may write."""
    for seconds in (0.0, 0.1, 0.5, 1.0):  # Windows needs a moment after a program has ended
        time.sleep(seconds)
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        _open(folder)
        for path, names, _ in os.walk(folder):  # it looks into them after this has opened them
            for name in names:
                _open(Path(path, name))


def _open(folder: Path) -> None:
    with contextlib.suppress(OSError):
        if not folder.is_symlink():
            folder.chmod(0o700)
