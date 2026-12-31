"""Say what the code that can go does, as far as the tests can show.

No test fails without it, but that has more than one reason: it may do nothing at all, or
only save time, or it may do something that no test looks at. Those are not the same to
whoever has to decide. So the tests that run it run again, with and without it, and all that
the function around it does is compared (see `inject/zavorra_watch.py`).
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from zavorra.changes import ChangedFile, git
from zavorra.errors import ZavorraError
from zavorra.pieces import WORD, Piece
from zavorra.search import Group, Search

UNUSED = "unused"  # nothing that stays has its name
NEVER = "never runs"
NOTHING = "nothing"
WORK = "work"  # the same, with less to do
UNCHECKED = "unchecked"
UNKNOWN = "unknown"

Marks = dict[str, Any]
_OUTPUT = {
    "prints": "what it prints or logs changes",
    "open": "the files it writes change",
    "subprocess.Popen": "the programs it starts change",
}


@dataclass(frozen=True)
class Effect:
    kind: str
    detail: str = ""
    test: str = ""  # one where it can be seen
    alone: bool = True  # not only when the rest goes too


class Watcher(Protocol):
    def watch(
        self, sources: Mapping[Path, str], tests: frozenset[str], file: Path, lines: list[int],
        methods: list[str],
    ) -> Marks | None: ...  # fmt: skip


def find_effects(
    search: Search, runner: Watcher, jobs: int, has_time: Callable[[], bool] = lambda: True
) -> dict[Piece, Effect]:
    comparison = _Comparison(search, runner, has_time)
    with ThreadPoolExecutor(jobs) as pool:
        try:
            found = list(pool.map(comparison.effect, search.accepted))
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            search.runner.stop()
            raise
    return dict(zip(search.accepted, found, strict=True))


def find_unused(root: Path, pieces: Group) -> dict[Piece, Effect]:
    """The definitions whose names stand nowhere else in the project, not even in a comment.

    A method that has the name of another counts as used.
    """
    named = {
        piece: {name for name in piece.names if not name.startswith("__")}
        for piece in pieces
        if piece.scope is None and piece.names
    }
    named = {piece: names for piece, names in named.items() if len(names) == len(piece.names)}
    if not named:
        return {}
    names = sorted(set().union(*named.values()))
    patterns = [part for name in names for part in ("-e", name)]
    try:
        found = git(root, "grep", "-nwFIz", "--untracked", *patterns, "--", "*.py", "*.pyi")
    except ZavorraError:
        return {}
    uses: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for each in found.split("\n"):
        path, _, rest = each.partition("\0")
        number, _, text = rest.partition("\0")
        if number.isdigit():
            for word in WORD.findall(text):
                uses[word].add((os.path.realpath(root / path), int(number)))
    own = {p: {(os.path.realpath(p.file.path), n) for n in p.deleted} for p in pieces}
    gone = set().union(*own.values())
    unused = {}
    for piece, names_of_it in named.items():
        used = set().union(*(uses[name] for name in names_of_it)) - own[piece]
        if not used:
            unused[piece] = Effect(UNUSED, "nothing in the project uses it")
        elif used <= gone:
            unused[piece] = Effect(UNUSED, "only lines that can go use it")
    return unused


def is_left_behind(root: Path, file: ChangedFile) -> bool:
    """Whether a file is new and nothing has its name: a script to try something, perhaps."""
    name = Path(file.name).stem
    if file.old_source is not None or not name.isidentifier() or name.startswith("__"):
        return False
    try:
        found = git(root, "grep", "-lwFIz", "--untracked", "-e", name)
    except ZavorraError:  # it finds nothing
        return True
    return not {each for each in found.split("\0") if each} - {file.name}


class _Comparison:
    def __init__(self, search: Search, runner: Watcher, has_time: Callable[[], bool]) -> None:
        self.search = search
        self.runner = runner
        self.has_time = has_time
        self._before: dict[tuple[object, ...], tuple[Marks | None, Marks | None]] = {}

    def effect(self, piece: Piece) -> Effect:
        if self.search.never_ran(piece):
            return Effect(NEVER)
        if (piece.scope is None and not piece.definition) or not self.has_time():
            return Effect(UNKNOWN)
        tests = self.search.reaching(piece)
        rest = [other for other in self.search.accepted if other is not piece]
        # On its own first. It may need others to go too, or the tests fail.
        for others in ([], rest):
            after = self._marks([*others, piece], piece, tests)
            if after is None:
                continue
            before, again = self._twice(others, piece, tests)
            if before is None or again is None:
                return Effect(UNKNOWN)
            effect = compare(before, again, after)
            if effect.kind in {WORK, UNCHECKED}:  # seen once, it could be chance
                second = self._marks([*others, piece], piece, tests)
                if second is None:
                    return Effect(UNKNOWN)
                other = compare(before, again, second)
                if other.kind != effect.kind:
                    effect = Effect(
                        NOTHING if UNCHECKED not in {effect.kind, other.kind} else UNKNOWN
                    )
            return replace(effect, alone=not others)
        return Effect(UNKNOWN)

    def _twice(
        self, without: Group, piece: Piece, tests: frozenset[str]
    ) -> tuple[Marks | None, Marks | None]:
        """Two runs with the piece there: the same ones for all the pieces of a function."""
        key = (piece.file, piece.scope or piece.names, tests)
        if without or (found := self._before.get(key)) is None:
            found = (self._marks(without, piece, tests), self._marks(without, piece, tests))
            if not without:
                self._before[key] = found
        return found

    def _marks(self, without: Group, piece: Piece, tests: frozenset[str]) -> Marks | None:
        sources = self.search.without(without)
        if sources is None or not tests:
            return None
        lines = [piece.scope[0]] if piece.scope else []
        methods = [] if piece.scope else sorted(piece.names)
        return self.runner.watch(sources, tests, piece.file.path, lines, methods)


def compare(before: Marks, again: Marks, after: Marks) -> Effect:
    """Two runs of the same code tell what is never the same, such as the time."""
    unsure = False
    watched = False
    for test in sorted(before["marks"].keys() | after["marks"].keys()):
        old, same, new = (each["marks"].get(test, {}) for each in (before, again, after))
        for name in sorted(old.keys() | new.keys()):
            a, b, c = (each.get(name, {"count": 0, "marks": []}) for each in (old, same, new))
            watched = watched or name != "output"
            if a == c:
                unsure = (
                    unsure
                    or a != b
                    or any(mark[-1] for mark in a["marks"])
                    or a["count"] > len(a["marks"])
                )
            elif a == b:
                return Effect(UNCHECKED, _difference(name, a, c), test)
            else:
                unsure = True
    if unsure or not watched:
        return Effect(UNKNOWN)
    usual = max(sum(each["work"].values()) for each in (before, again))
    more = sum(after["work"].values()) > usual
    return Effect(WORK if more else NOTHING)


def _difference(name: str, before: dict[str, Any], after: dict[str, Any]) -> str:
    for old, new in zip(before["marks"], after["marks"], strict=False):
        if old == new:
            continue
        if name == "output" or old[0] in _OUTPUT:
            return _OUTPUT.get(old[0], f"what it does to files or programs changes ({old[0]})")
        if old[:2] != new[:2]:
            return f"{new[0]} {new[1]}, not {old[1]}" if old[0] == new[0] else \
                f"{new[0]} {new[1]}, where it {old[0]} {old[1]}"  # fmt: skip
        left = old[3].keys() | new[3].keys()
        names = [name for name in left if old[3].get(name) != new[3].get(name)]
        written = sorted(name for name in names if name.startswith("file "))
        if written:
            return f"writes something else to {re.split(r'[/\\]', written[0])[-1]}"
        inner = [name for name in names if "." in name]
        if old[2] != new[2] and not inner:
            return f"{new[0]} another {new[1]}"
        return f"leaves another {min(inner or names, key=lambda name: (len(name), name))}"
    if name == "output":
        kinds = {mark[0] for mark in (*before["marks"], *after["marks"])}
        return _OUTPUT["prints" if "prints" in kinds else min(kinds)]
    return f"ends {after['count']} times, not {before['count']}"
