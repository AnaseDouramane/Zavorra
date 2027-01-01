"""What a compiler has said once, so that nobody has to ask it again.

When a name is not there any more, or nothing uses it, the same error comes back in every try
without the same lines. A build takes seconds, and to remember this takes none.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

_RUST = "0405|0412|0422|0423|0425|0432|0433|0531|0560|0599|0609"
_ERRORS = [
    re.compile(pattern, re.MULTILINE)
    for pattern in (
        # A file, a line, and the first of the other groups that is there: a name.
        r"^(?:\[ERROR\] )?(/?\S.*?\.java):\[(\d+),\d+\].* cannot find symbol\s*\n"
        r"(?:\[ERROR\])?\s+symbol:\s+\w+ (\w+)",
        r"^(.+?\.java):(\d+): error: cannot find symbol\n.*\n.*\n\s+symbol:\s+\w+ (\w+)",
        r"^\s*(.+?\.cs)\((\d+),\d+\): error CS\d+: .*?"
        r"(?:The name|type or namespace name|a definition for) '(\w+)",
        r"(?:^|\s)(\S+?\.go):(\d+):\d+: (?:undefined: (?:\w+\.)?(\w+)"
        r"|declared and not used: (\w+)|\S*\.(\w+) undefined \()",
        rf"^error\[E(?:{_RUST})\]: .*?`(?:\w+::)*(?P<name>\w+)!?`.*\n"
        r"\s*--> (?P<path>.+?):(?P<line>\d+):",
        r"^(.+?\.(?:c|h|cc|hh|cpp|hpp|cxx)):(\d+):\d+: error: "
        r"(?:.*?[\u2018'](\w+)[\u2019'] (?:undeclared|was not declared)"
        r"|use of undeclared \w+ '(\w+)')",
    )
]
Place = tuple[Path, int]


class _Lesson(NamedTuple):
    """Without the word in the lines `gone`, it cannot stay in the line `at`."""

    word: str
    gone: frozenset[Place]
    at: Place


class Lessons:
    """Of the versions of some files that do not compile. Lines that go are left blank."""

    def __init__(self, root: Path, originals: Mapping[Path, str]) -> None:
        self._root = root
        self._lines = {path: source.split("\n") for path, source in originals.items()}
        self._lessons: set[_Lesson] = set()

    def learn(self, sources: Mapping[Path, str], log: str, place: Path, folder: Path) -> None:
        """Read what was said of `sources` in the folder `place`, by a tool that ran in `folder`."""
        changed = self._changed(sources)
        if not changed:
            return
        for file, line, word in _errors(log):
            path = self._find(file, place, folder)
            if path is None or word not in _words(self._line(sources, (path, line))):
                continue
            gone = frozenset(
                where
                for where, (old, new) in changed.items()
                if word in _words(old) and word not in _words(new)
            )
            if gone:
                self._lessons.add(_Lesson(word, gone, (path, line)))

    def fails(self, sources: Mapping[Path, str]) -> bool:
        """Whether it is known that these do not compile."""
        if not self._lessons or not (changed := self._changed(sources)):
            return False
        return any(
            word in _words(self._line(sources, at))
            and all(where in changed and word not in _words(changed[where][1]) for where in gone)
            for word, gone, at in tuple(self._lessons)
        )

    def _changed(self, sources: Mapping[Path, str]) -> dict[Place, tuple[str, str]]:
        """The lines that are not as they were. Nothing when they are not where they were."""
        changed = {}
        for path, source in sources.items():
            old, new = self._lines[path], source.split("\n")
            if len(old) != len(new):
                return {}
            for number, (before, after) in enumerate(zip(old, new, strict=True), 1):
                if before != after:
                    changed[path, number] = (before, after)
        return changed

    def _line(self, sources: Mapping[Path, str], at: Place) -> str:
        path, number = at
        if path in sources:
            lines: Sequence[str] = sources[path].split("\n")
        else:
            if path not in self._lines:
                text = path.read_text(encoding="utf-8", errors="replace")
                self._lines[path] = text.split("\n")
            lines = self._lines[path]
        return lines[number - 1] if 0 < number <= len(lines) else ""

    def _find(self, file: str, place: Path, folder: Path) -> Path | None:
        """The file in the project that a tool means."""
        for start in (folder, place):
            path = Path(os.path.realpath(start / file))
            if path.is_relative_to(top := Path(os.path.realpath(place))):
                found = self._root / path.relative_to(top)
                if found.is_file():
                    return found
        return None


def _errors(log: str) -> Iterator[tuple[str, int, str]]:
    for pattern in _ERRORS:
        for match in pattern.finditer(log):
            if "name" in pattern.groupindex:
                yield match["path"], int(match["line"]), match["name"]
            else:
                file, line, *names = match.groups()
                yield file, int(line), next(name for name in names if name)


def _words(line: str) -> list[str]:
    return re.findall(r"\w+", line)
