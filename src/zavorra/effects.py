"""Say what the code that can go does, as far as the tests can show.

No test fails without it, but that has more than one reason: it may do nothing at all, or
only save time, or it may do something that no test looks at. Those are not the same to
whoever has to decide. So the tests that run it run again, with and without it, and all that
the function around it does is compared (see `inject/zavorra_watch.py`).
"""

from __future__ import annotations

import ast
import os
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from zavorra.changes import ChangedFile, git
from zavorra.errors import ZavorraError
from zavorra.mentions import lines_with
from zavorra.pieces import WORD, FilePieces, Piece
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
    "os.putenv": "the environment variables it sets change",
    "os.unsetenv": "the environment variables it sets change",
}


@dataclass(frozen=True)
class Effect:
    kind: str
    detail: str = ""
    test: str = ""  # one where it can be seen
    alone: bool = True  # not only when the rest goes too
    # A call in which it matters ("call", "with", "without"), though no test checks one.
    example: dict[str, Any] | None = None
    tried: int = 0  # calls that no test makes, in which it does not


class Watcher(Protocol):
    def prepare(self, base: dict[Path, str], tries: int) -> None: ...

    def watch(
        self, sources: Mapping[Path, str], tests: frozenset[str], file: Path, lines: list[int],
        methods: list[str],
    ) -> Marks | None: ...  # fmt: skip

    def probe(
        self, sources: Mapping[Path, str], others: Mapping[Path, str], tests: frozenset[str],
        file: Path, about: dict[str, Any],
    ) -> dict[str, Any] | None: ...  # fmt: skip


def find_effects(
    search: Search, runner: Watcher, jobs: int, has_time: Callable[[], bool] = lambda: True
) -> dict[Piece, Effect]:
    effects: dict[Piece, Effect] = {}
    with ThreadPoolExecutor(jobs) as pool, ThreadPoolExecutor(jobs) as runs:
        few = 2 * len(search.accepted) <= jobs
        comparison = _Comparison(search, runner, has_time, runs if few else None)
        try:
            # On its own first. It may need others to go too, or the tests fail.
            for alone in (True, False):
                left = [piece for piece in search.accepted if piece not in effects]
                base = search.without([] if alone else search.accepted)
                if left and base is not None and has_time():
                    runner.prepare(base, 2 + len(left))
                    found = pool.map(lambda piece, a=alone: comparison.effect(piece, a), left)
                    effects |= {p: e for p, e in zip(left, found, strict=True) if e is not None}
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            runs.shutdown(wait=False, cancel_futures=True)
            search.runner.stop()
            raise
    return {piece: effects.get(piece) or comparison.guess(piece) for piece in search.accepted}


def find_unused(
    root: Path, pieces: Group, patterns: Sequence[str] = ("*.py", "*.pyi")
) -> dict[Piece, Effect]:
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
    names = set().union(*named.values())
    uses: dict[str, set[tuple[str, int]]] = defaultdict(set)
    real: dict[str, str] = {}
    for path, number, text in lines_with(root, names, patterns):
        if path not in real:
            real[path] = os.path.realpath(root / path)
        for word in names.intersection(WORD.findall(text)):
            uses[word].add((real[path], number))
    own = {p: {(p.file.real, n) for n in p.deleted} for p in pieces}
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
    def __init__(
        self, search: Search, runner: Watcher, has_time: Callable[[], bool],
        pool: ThreadPoolExecutor | None = None,
    ) -> None:  # fmt: skip
        self.pool = pool  # for the runs of one piece, when there are few pieces
        self.search = search
        self.runner = runner
        self.has_time = has_time
        self._before: dict[tuple[object, ...], tuple[Marks | None, Marks | None]] = {}

    def guess(self, piece: Piece) -> Effect:
        return Effect(NEVER if self.search.never_ran(piece) else UNKNOWN)

    def effect(self, piece: Piece, alone: bool) -> Effect | None:
        """What happens when only this goes, or when it is the last one to go. None: errors."""
        effect = self.guess(piece)
        if (piece.scope is None and not piece.definition) or not self.has_time():
            return effect
        others = [] if alone else [other for other in self.search.accepted if other is not piece]
        before, after = self.search.without(others), self.search.without([*others, piece])
        if before is None or after is None:
            return None
        if effect.kind != NEVER:
            seen = self._in_tests(piece, others)
            if seen is None:
                return None
            effect = seen
        effect = replace(effect, alone=alone)
        if piece.scope is None or effect.kind == UNCHECKED or not self.has_time():
            return effect
        about = {
            "line": piece.scope[0],
            "words": sorted(piece.words),
            "constants": self._constants(piece),
        }
        tests = self.search.reaching(piece)
        found = self.runner.probe(before, after, tests, piece.file.path, about)
        if found is None:
            return effect
        return replace(effect, example=found["example"], tried=found["same"])

    def _constants(self, piece: Piece) -> list[object]:
        """Those in the piece, and then those in the rest of its function."""
        assert piece.scope is not None
        inside: dict[object, None] = {}
        around: dict[object, None] = {}
        parts = self.search.files[piece.file]
        assert isinstance(parts, FilePieces)
        for node in ast.walk(parts.tree):
            if (
                isinstance(node, ast.Constant)
                and piece.scope[0] <= node.lineno <= piece.scope[1]
                and isinstance(node.value, str | int | float)
                and len(repr(node.value)) < 100
            ):
                mine = node.lineno in piece.deleted or node.lineno in piece.body
                (inside if mine else around)[node.value] = None
        return [*inside, *(value for value in around if value not in inside)][:30]

    def _in_tests(self, piece: Piece, others: Group) -> Effect | None:
        tests = self.search.reaching(piece)
        rest = [*others, piece]
        # What depends on the time differs between two runs with the piece there, if the one
        # without it is between them or together with the first.
        if self.pool is not None:
            after, before = self._together(rest, others, piece, tests)
            if after is None:
                return None
            second, last = self._together(rest, others, piece, tests)
            again = last
        else:
            after = self._marks(rest, piece, tests)
            if after is None:
                return None
            before, again = self._twice(others, piece, tests)
            second = last = None
        if before is None or again is None:
            return Effect(UNKNOWN)
        effect = compare(before, again, after)
        if effect.kind in {WORK, UNCHECKED}:  # seen once, it could be chance
            if self.pool is None:
                second = self._marks(rest, piece, tests)
                last = self._marks(others, piece, tests)
            if second is None or last is None:
                return Effect(UNKNOWN)
            other = compare(before, last, second)
            if other.kind != effect.kind:
                return Effect(NOTHING if UNCHECKED not in {effect.kind, other.kind} else UNKNOWN)
        return effect

    def _together(
        self, rest: Group, others: Group, piece: Piece, tests: frozenset[str]
    ) -> tuple[Marks | None, Marks | None]:
        assert self.pool is not None
        runs = [self.pool.submit(self._marks, group, piece, tests) for group in (rest, others)]
        return runs[0].result(), runs[1].result()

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
            return _output(old[0])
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
        return _output("prints" if "prints" in kinds else min(kinds))
    return f"ends {after['count']} times, not {before['count']}"


def _output(kind: str) -> str:
    return _OUTPUT.get(kind, f"what it does to files or programs changes ({kind})")
