"""What a test tool of any language has to say to Zavorra."""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zavorra.languages.code import CodePieces

MANY_SWITCHES = 10_000  # the last number, with room for all those of a change
INJECT = Path(__file__).parent / "inject"
ANY = "*"  # in place of a test, after the first part of a unit and a space: it can be any
QUIET = " (no warning)"  # after the name of a test: it has to stay so


Texts = Mapping[tuple[int, int], str]  # what to write in a source, by line and byte
Around = Callable[[Texts], Texts]


def same(texts: Texts) -> Texts:
    return texts


@dataclass(frozen=True)
class Case:
    """A test that ran. A unit is what the tool can run on its own, such as a file."""

    unit: str
    name: str
    status: str  # "passed", "failed" or "skipped"
    seconds: float = 0.0
    group: str = ""  # to show in place of the unit

    @property
    def id(self) -> str:
        group = self.group or self.unit
        return f"{group} > {self.name}" if group else self.name


@dataclass(frozen=True)
class Check:
    """Something that has to go well besides the tests, such as the type checker."""

    name: str
    command: tuple[str, ...]
    first: bool = False  # before the tests, which cannot run if it fails
    errors: str = ""  # how each error looks, to tell the new ones when some were there before
    builds: bool = False  # what the tests run
    implied: bool = False  # it goes well whenever the tests can run
    live: bool = False  # it stays there to answer: see `zavorra.languages.live`
    keeps: bool = False  # what it knows from the last time is in the temporary folder


@dataclass(eq=False)
class Toolchain:
    """A test tool, in a folder of the project."""

    root: Path  # of the repository
    directory: Path  # where it runs
    args: list[str] = field(default_factory=list)  # what the user wants to add
    checks: list[list[Check]] = field(default_factory=list)  # of each, the first that works
    name: str = "tests"
    skip: frozenset[str] = frozenset()  # folders not worth a copy
    selects: bool = True  # whether it can run only some units
    most: int = 200  # units to name one by one: with more, everything runs
    named: int = 10**9  # the same: with more, all that is in the same file, package or program
    knows_tests: bool = True  # and not only whether all of them pass
    compiles: bool = False  # running the tests builds them, which can take any time
    starts: str = ""  # what it says when it has built the tests and they run
    unbuilt: str = ""  # what it says when it could not build all of them
    relaxed: tuple[str, ...] = ()  # to add to what builds the probes: no linter likes them
    fails: str = ""  # how it says that a test fails, while the others run: (package, and) name
    hurries: bool = False  # it begins with the tests that may fail
    builds_fast: bool = False  # see `directly`: no need to do without a build
    seeds: tuple[str, ...] = ()  # what it builds is slow to do again: take it from another copy

    def above(self) -> Toolchain | None:
        """The test tool of a folder further up, if there is one."""
        return None

    def where(self, place: Path) -> Path:
        """Its folder in a copy of the project."""
        return place / self.directory.relative_to(self.root)

    def environment(self) -> dict[str, str]:
        return {}

    def prepare(self, place: Path) -> list[list[str]]:
        """What to run once in each copy of the project."""
        return []

    def servers(self) -> list[list[str]]:
        """Programs that make the others faster as long as they are there."""
        return []

    def end(self) -> None:
        """Take away what the servers leave when they are stopped."""

    def before(self, place: Path) -> None:
        """Take away what an earlier run has left, such as its reports."""

    def clean(self, place: Path, written: Iterable[Path], whole: bool) -> None:
        """Take away what was built from an earlier version of these files.

        With `whole`, so that everything is built again, whatever they have in them.
        """

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        """What to run. After one that fails the others run only without `stop`."""
        raise NotImplementedError

    def ending(self, seconds: int) -> list[str]:
        """What to add to a command, so that tests that go on for longer are stopped.

        For a tool that builds them first: nobody else knows when they start.
        """
        return []

    def quickly(self, place: Path, command: Sequence[str]) -> list[str]:
        """One of `commands`, or a check, for no more than most tries need.

        The run at the end does without this, and when it fails, so do those after it.
        """
        return [*command]

    def implies(self, check: Check, quick: bool) -> bool:
        """Whether a check goes well when the tests can run."""
        return check.implied

    def hear(self, place: Path, command: Sequence[str], log: str, fine: bool) -> str:
        """Learn from what a command has said. Returns what matters of it."""
        return log

    def folder(self, place: Path, command: Sequence[str]) -> Path:
        """Where a command runs in a copy of the project."""
        return self.where(place)

    # For most tries, without the tool itself: see `zavorra.languages.javac`

    def get_ready(self, place: Path, folder: Path) -> bool:
        """Whether it knows enough for that, after all the tests have run. `folder`: for files."""
        return False

    def agrees(self, expected: Mapping[str, Set[str]], found: Mapping[str, Set[str]]) -> bool:
        """Compare the tests that have passed in each unit, with the tool and without it."""
        return False

    def build(self, place: Path) -> str | None:
        """Build what has changed since the last time. Returns what is wrong; None: no idea."""
        return None

    def directly(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool,
        first: Sequence[tuple[str, str]],
    ) -> list[list[str]] | None:  # fmt: skip
        """In place of `commands`, when what `build` has built is enough.

        `first`: units and tests that may fail, to run before the others if it can (`hurries`).
        """
        return None

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        raise NotImplementedError

    def test_files(self, units: Iterable[str]) -> set[Path]:
        """The files that the tests are in, if the units tell."""
        return set()

    def covers(self, path: Path, units: Iterable[str]) -> bool:
        """Whether a file belongs with some tests, though none runs any of it."""
        return False

    # To see which lines run

    def traces(self, parts: CodePieces) -> bool:
        """Whether it can tell which lines of a file run."""
        return False

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        """The source with a call for each probe. The first has the number `first`.

        `around` adds the switches to what goes at each place: see `zavorra.languages.switches`.
        """
        raise NotImplementedError

    def asks(self, parts: CodePieces) -> str:
        """The condition that a switch is on, with `%d` for its number. Nothing: there are none."""
        return ""

    def helpers(self, files: Iterable[CodePieces]) -> dict[Path, str]:
        """Files that those calls need."""
        return {}

    def tracing(self, hits: Path) -> dict[str, str]:
        """Variables of the environment, for the probes to write in the folder `hits`."""
        return {"ZAVORRA_HITS": str(hits)}

    def unit_of(self, place: Path, key: str) -> str | None:
        """The unit that a probe tells of."""
        return key or None


def insert(source: str, texts: Texts) -> str:
    """The source with some text at some places, given by line and byte."""
    lines = [line.encode() for line in source.split("\n")]
    for (line, column), text in sorted(texts.items(), reverse=True):
        old = lines[line - 1]
        lines[line - 1] = old[:column] + text.encode() + old[column:]
    return b"\n".join(lines).decode()


def junit(paths: Iterable[Path]) -> list[tuple[ElementTree.Element, str, float]]:
    """The tests in reports that many tools write in the form of JUnit."""
    cases = []
    for path in paths:
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            continue
        for case in root.iter("testcase"):
            children = {child.tag for child in case}
            status = "failed" if children & {"failure", "error"} else \
                "skipped" if "skipped" in children else "passed"  # fmt: skip
            cases.append((case, status, number(case.get("time"))))
    return cases


def number(text: object) -> float:
    try:
        return float(str(text or "0").replace(",", ""))
    except ValueError:
        return 0.0


def nearest(path: Path, root: Path, *names: str) -> Path | None:
    """The first folder with one of these files, from a file up to the repository."""
    for folder in path.parents:
        if any(any(folder.glob(name)) for name in names):
            return folder
        if folder == root:
            break
    return None


def highest(path: Path, root: Path, *names: str) -> Path | None:
    """The last folder with one of these files, on the way up to the repository."""
    found = None
    for folder in path.parents:
        if any(any(folder.glob(name)) for name in names):
            found = folder
        if folder == root:
            break
    return found


def lenient(
    paths: Iterable[Path], root: Path, names: Sequence[str], strict: Sequence[tuple[str, str]]
) -> dict[Path, str]:
    """The settings above some files, without what makes an error of a warning.

    Probes are not what a linter likes, and they are there for one run.
    """
    folders = {folder for path in paths for folder in path.parents if folder.is_relative_to(root)}
    found = {}
    for path in sorted(path for folder in folders for name in names for path in folder.glob(name)):
        before = text = path.read_text(encoding="utf-8", errors="surrogateescape")
        for pattern, instead in strict:
            text = re.sub(pattern, instead, text)
        if text != before:
            found[path] = text
    return found


def read_json(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def relative(path: str, place: Path) -> str:
    """A path that a tool gave, as it is in the project."""
    if not os.path.isabs(path):
        return path
    return Path(os.path.relpath(os.path.realpath(path), place)).as_posix()


def matches(pattern: str, path: Path) -> bool:
    try:
        return re.search(pattern, path.read_text(encoding="utf-8", errors="replace")) is not None
    except OSError:
        return False
