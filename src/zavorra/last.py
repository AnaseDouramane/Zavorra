"""Keep the last result in the git folder, and what `--apply` replaced.

A search can take minutes. When nothing changed since the last one, `--apply` after a look
at the list has only to write the files and to run the tests on them.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from zavorra import __version__
from zavorra.changes import Change, git
from zavorra.errors import ZavorraError
from zavorra.report import Finding, Result

_LARGE = 10**7


def state_of(change: Change, directory: Path, asked: Sequence[str]) -> str:
    """A digest of all that git sees in the project, and of what was asked."""
    root = change.root
    digest = hashlib.sha256()
    digest.update(json.dumps([__version__, change.base, str(directory), *asked]).encode())
    digest.update(git(root, "rev-parse", "HEAD").encode())
    digest.update(git(root, "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv").encode())
    for name in git(root, "ls-files", "-z", "-o", "--exclude-standard").split("\0"):
        path = root / name
        if any(part == "__pycache__" or part[:1] == "." for part in path.relative_to(root).parts):
            continue  # what the tests and other tools leave behind
        if name and path.is_file():
            size = path.stat().st_size
            # Not worth reading whole. Code never is that long.
            data = path.read_bytes() if size < _LARGE else f"{size} {path.stat().st_mtime}".encode()
            digest.update(name.encode(errors="replace") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def _folder(root: Path) -> Path:
    return root / git(root, "rev-parse", "--git-path", "zavorra").strip()


def _write(root: Path, name: str, content: object) -> None:
    folder = _folder(root)
    folder.mkdir(exist_ok=True)
    part = folder / f"{name}.{os.getpid()}"
    part.write_text(json.dumps(content), encoding="utf-8")
    part.replace(folder / name)


def store(root: Path, state: str, result: Result) -> None:
    with contextlib.suppress(OSError):  # nobody may write there: the next time takes longer
        _write(root, "last.json", {"state": state, "result": asdict(result)})


def load(root: Path, state: str) -> Result | None:
    try:
        saved = json.loads((_folder(root) / "last.json").read_text(encoding="utf-8"))
        if saved["state"] != state:
            return None
        result = Result(**saved["result"])
        result.findings = [Finding(**finding) for finding in saved["result"]["findings"]]
        result.sources = {name: (old, new) for name, (old, new) in result.sources.items()}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return result


def _inside(root: Path, name: str) -> Path:
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()):
        raise ZavorraError(f"{name} is not in this project; nothing written")
    return path


def apply(root: Path, result: Result) -> None:
    """Write the files without the lines that can go. `undo` puts them back."""
    replaced: dict[str, tuple[str, str]] = {}
    for name, (before, after) in result.sources.items():
        encoding = result.encodings[name]
        if _inside(root, name).read_bytes() != before.encode(encoding):
            raise ZavorraError(f"{name} changed in the meantime; nothing written")
        # Latin-1 stands for bytes here.
        old, new = (text.encode(encoding).decode("latin-1") for text in (before, after))
        replaced[name] = (old, new)
    try:
        _write(root, "undo.json", replaced)
    except OSError as error:
        raise ZavorraError(f"could not save what to undo, so nothing written: {error}") from None
    for name, (_, new) in replaced.items():
        (root / name).write_bytes(new.encode("latin-1"))


def undo(root: Path) -> list[str]:
    """Put back what the last `apply` replaced."""
    path = _folder(root) / "undo.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        replaced = {
            _inside(root, name): (old.encode("latin-1"), new.encode("latin-1"))
            for name, (old, new) in saved.items()
        }
    except (OSError, ValueError, TypeError, AttributeError):
        raise ZavorraError("there is nothing to undo") from None
    for place, (old, new) in replaced.items():
        now = place.read_bytes() if place.is_file() else b""
        if now not in (old, new):
            raise ZavorraError(f"{place.relative_to(root)} changed since then; nothing written")
    for place, (old, _) in replaced.items():
        place.write_bytes(old)
    path.unlink()
    return list(saved)
