"""Copies of the project where the tests run, so that your files stay as they are."""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping, Set
from pathlib import Path

LINKED = {"node_modules", "vendor", ".yarn", "bower_components"}  # large, and nobody writes there
LEFT_OUT = {".hg", ".svn", ".venv", "venv", "__pycache__", ".idea", ".vs", ".gradle", ".tox"}
CACHES = {".cache", ".vite", ".vite-temp", ".vitest", ".package-lock.json"}  # tools write there


def temporary(root: Path) -> Path:
    """A folder for the copies, on the disk of the project if possible: files can be linked."""
    device = root.stat().st_dev
    for parent in (Path(tempfile.gettempdir()), Path.home() / ".cache"):
        with contextlib.suppress(OSError):
            parent.mkdir(exist_ok=True)
            if parent.stat().st_dev == device:
                return Path(tempfile.mkdtemp(prefix="zavorra-", dir=parent)).resolve()
    return Path(tempfile.mkdtemp(prefix="zavorra-")).resolve()


def scratch() -> Path:
    """A folder for what the tests write. Its name is short: it can be part of a socket's."""
    short = Path("/tmp")
    parent = short if sys.platform == "darwin" and short.is_dir() else Path(tempfile.gettempdir())
    return Path(tempfile.mkdtemp(prefix="zv", dir=parent))


class Workspace:
    """`since`: when the first tests began. What was written later is never linked."""

    def __init__(
        self, root: Path, path: Path, encodings: Mapping[Path, str], skip: Set[str], since: int
    ):
        self.root = root.resolve()
        self.path = path
        self._encodings = encodings
        self._changed: dict[Path, str | None] = {}  # what is not here as it is in the project
        self._others: dict[Path, bytes | None] = {}  # files that are not judged, as they were
        self.written: set[Path] = set()  # every file that has ever been something else
        self.ready: set[object] = set()  # the tools that have done what they do only once
        self._since = since
        self._linked: list[Path] = []  # folders with files that are yours, by another name
        self._copy(self.root, self.path, LEFT_OUT | skip, linked=False)

    def place(self, path: Path) -> Path:
        return self.path / path.relative_to(self.root)

    def write(
        self, sources: Mapping[Path, str], originals: Mapping[Path, str]
    ) -> dict[Path, str | None]:
        """Make the files like `sources`, and the others as they were. Returns what changed."""
        wanted: dict[Path, str | None] = {
            path: source for path, source in sources.items() if source != originals.get(path)
        }
        written = {
            path: wanted[path] if path in wanted else originals.get(path)
            for path in wanted.keys() | self._changed.keys()
            if path not in self._changed
            or path not in wanted
            or wanted[path] != self._changed[path]
        }
        for path, source in written.items():
            place = self.place(path)
            if path not in originals and path not in self._others:
                self._others[path] = place.read_bytes() if place.is_file() else None
            place.unlink(missing_ok=True)  # it can be the same file as yours, by another name
            if source is not None:
                place.parent.mkdir(parents=True, exist_ok=True)
                encoding = self._encodings.get(path, "utf-8")
                place.write_bytes(source.encode(encoding, "surrogateescape"))
            elif path not in wanted and (content := self._others.get(path)) is not None:
                place.write_bytes(content)
        self._changed = wanted
        self.written |= written.keys()
        return written

    def part_from_yours(self) -> None:
        """Copy the linked files that the tests have written to, so that they do it no more."""
        folders, self._linked = self._linked, []
        while folders:
            with contextlib.suppress(OSError), os.scandir(folders.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False) and self._is_written(entry):
                        part = f"{entry.path}.zavorra"
                        shutil.copy2(entry.path, part)
                        os.replace(part, entry.path)

    def unlock(self) -> None:
        """Take away the files that are read-only, as those of git are: Windows keeps them.

        Until then a linked one is yours too, by another name, and yours has to stay read-only.
        """
        for folder, _, names in os.walk(self.path):
            for path in (Path(folder, name) for name in names):
                with contextlib.suppress(OSError):
                    mode = path.lstat().st_mode
                    if path.is_symlink() or mode & stat.S_IWRITE:
                        continue
                    yours = self.root / path.relative_to(self.path)
                    linked = yours.is_file() and yours.samefile(path)
                    try:
                        path.chmod(mode | stat.S_IWRITE)
                        path.unlink()
                    finally:
                        if linked:
                            yours.chmod(mode)

    def _is_written(self, entry: os.DirEntry[str]) -> bool:
        # Not entry.stat(): on Windows a folder does not know what was written by another name.
        return os.stat(entry.path, follow_symlinks=False).st_mtime_ns >= self._since

    def _copy(self, source: Path, target: Path, skip: Set[str], linked: bool) -> None:
        target.mkdir(parents=True, exist_ok=True)
        try:
            entries = list(os.scandir(source))
        except OSError:
            return
        for entry in entries:
            place = target / entry.name
            if entry.name in skip or (linked and entry.name in CACHES):
                continue
            with contextlib.suppress(OSError):  # something that went away, or nobody may read
                if entry.is_symlink():
                    place.symlink_to(self._goes_to(entry, source))
                elif entry.is_dir():
                    below = (
                        linked
                        or entry.name in LINKED
                        or (entry.name == "objects" and source.name == ".git")
                    )
                    if below and not linked:
                        self._linked.append(place)
                    self._copy(Path(entry.path), place, skip if not below else set(), below)
                elif entry.is_file():
                    if entry.name == ".git":
                        continue  # of a worktree or a submodule: it would lead to your repository
                    if linked and not self._is_written(entry):
                        try:
                            os.link(entry.path, place)
                            continue
                        except OSError:
                            pass  # on another disk
                    shutil.copy2(entry.path, place)

    def _goes_to(self, link: os.DirEntry[str], folder: Path) -> str:
        """Where a link goes in the copy: to what is there, or else to the same as yours does."""
        goes_to = os.readlink(link.path)
        absolute = Path(os.path.normpath(folder / goes_to))
        if not absolute.is_relative_to(self.root):
            return str(absolute)
        if os.path.isabs(goes_to):
            return str(self.path / absolute.relative_to(self.root))
        return goes_to
