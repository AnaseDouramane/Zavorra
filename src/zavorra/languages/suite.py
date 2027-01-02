"""Run the tests of any language on copies of the project.

It does for `Search` what `zavorra.runner` does for Python. Here a try is a run of the test
tool of the project, with the files that differ written to a copy of it.
"""

from __future__ import annotations

import contextlib
import itertools
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from zavorra.changes import environment
from zavorra.errors import ZavorraError
from zavorra.languages.code import CodePieces
from zavorra.languages.lessons import Lessons
from zavorra.languages.live import Live
from zavorra.languages.switches import OFF, Board, Texts
from zavorra.languages.toolchain import QUIET, Case, Check, Toolchain
from zavorra.languages.workspace import Workspace, scratch, temporary
from zavorra.remove import remove
from zavorra.runner import SEED, Baseline

MIN_TIMEOUT = 60.0
BUILDS = 4  # with fewer switches each time, and with none in the end
MORE_MEMORY = 2**30  # bytes, above twice what the tests need with nothing gone
MIN_ALONE = 15.0  # the same, for some tests that are there to run
FAST = 5.0  # seconds for all the tests, to run some of them again and again
PATIENCE = 20  # seconds to wait for another thread, until it is known what that saves
ENOUGH = 6  # times to ask the switches before it is clear whether they help
LIKELY = 5  # tests to run before the others, since they have just failed
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


@dataclass
class Switched:
    """A copy of the project where statements can be off without another build."""

    place: Workspace
    board: Board
    passed: set[str]  # the tests that pass there with nothing off
    gone: dict[Path, set[int]] = field(default_factory=dict)  # what is known not to be needed
    fine: dict[frozenset[int], set[str]] = field(default_factory=lambda: defaultdict(set))
    lock: threading.Lock = field(default_factory=threading.Lock)
    asked: list[tuple[float, bool]] = field(default_factory=list)  # seconds, and whether it told
    tried: list[float] = field(default_factory=list)  # seconds of the tries with a build

    def is_worth_it(self) -> bool:
        """Whether asking first takes less time than it saves."""
        if len(self.asked) < ENOUGH or len(self.tried) < 2:
            return True
        seconds = sum(time for time, _ in self.asked)
        saved = sum(told for _, told in self.asked) * sum(self.tried) / len(self.tried)
        return seconds < saved

    @property
    def patience(self) -> float:
        """How long to wait for this copy, when somebody else is using it, before a build."""
        if not self.asked or not self.tried:
            return PATIENCE
        asked = sum(time for time, _ in self.asked) / len(self.asked)
        return max(0.0, sum(self.tried) / len(self.tried) - asked)


class Watch:
    """What a tool says while it runs, to know at once that a test has failed."""

    def __init__(self, path: Path, fails: str, wanted: Set[str]) -> None:
        self._path, self._read = path, 0
        self._fails, self._wanted = re.compile(fails, re.MULTILINE), wanted

    def has_failed(self) -> bool:
        with self._path.open("rb") as stream:
            stream.seek(self._read)
            new = stream.read()
        new = new[: new.rfind(b"\n") + 1]  # only whole lines
        self._read += len(new)
        text = _ANSI.sub("", new.decode("utf-8", "replace"))
        return any(match[2] in self._wanted for match in self._fails.finditer(text))


@dataclass
class Outcome:
    passed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)
    units: dict[str, tuple[int, str]] = field(default_factory=dict)  # test -> tool, unit
    times: dict[str, float] = field(default_factory=dict)
    ended: bool = True  # not too slow, nor interrupted
    built: bool = True  # what has to go well before the tests did
    clean: dict[int, bool] = field(default_factory=dict)  # tool -> it said that all is well
    log: str = ""


class Suite:
    def __init__(
        self,
        root: Path,
        tools: Sequence[Toolchain],
        files: Sequence[CodePieces],
        jobs: int = 1,
        say: Callable[[str], None] = lambda text: None,
    ) -> None:
        self.root = root.resolve()
        self.tools = list(tools)
        self.files = list(files)
        self.jobs = jobs
        self.runs = 0
        self.blind: list[str] = []
        self.also: set[str] = set()  # what has to go well and is not a test
        self.checks: list[Check] = []
        self._errors: dict[str, Counter[str]] = {}  # check -> what it says anyway
        self._live: dict[str, Live] = {}
        self._servers: list[subprocess.Popen[bytes]] | None = None
        self.traced: set[Path] = set()  # the files where it is known what runs
        self._say = say
        self._originals = {self._real(p.file.path): p.file.source for p in files}
        self._encodings = {self._real(p.file.path): p.file.encoding for p in files}
        self._baseline: Baseline | None = None
        self._where: dict[str, tuple[int, str]] = {}
        self._bad: set[str] = set()  # tests that fail as it is, now and then at least
        self._bad_units: set[tuple[int, str]] = set()  # with one that has another name each time
        self._halts = True  # until a run ends at a test that nobody asked for
        self._quick = True  # until something goes wrong only without it
        self._stable: set[str] = set()  # the tests that have the same name each time
        self._renamed: dict[tuple[int, str], tuple[str, int, int]] = {}
        self._good: dict[tuple[tuple[str, str], ...], set[str]] = defaultdict(set)
        self._blamed: set[str] = set()
        self._last = threading.local()  # what each thread has asked
        self._recent: list[str] = []  # the tests that failed, the last one first
        self._ends_well: dict[int, bool] = {}  # tools whose last word means something
        self._lessons = Lessons(self.root, self._originals)
        self._broken = ""  # what a build that fails has said
        self._dark = False  # nothing tells which lines run
        self._idle: set[int] = set()  # tools that run no test by themselves
        self._timeout: float | None = None
        self._start = math.inf  # seconds that a try takes without the tests
        self._memory = 0  # bytes that the tests need
        self._patience = math.inf  # the same, for what has no timeout
        self._started = time.monotonic()
        self._running: set[subprocess.Popen[bytes]] = set()
        self._stopped = False
        self._lock = threading.Lock()
        self._temporary = temporary(root)
        self._places: list[Workspace] = []
        self._scratch = scratch()
        self._scratches = itertools.count()
        self._since = time.time_ns() - 10**7  # the clock of the disk is a bit late
        self._free: queue.SimpleQueue[Workspace] = queue.SimpleQueue()
        self._made = 0
        self._switched: Switched | None = None

    # What Search asks

    def baseline(self, look: bool = True) -> Baseline:
        """Run everything as it is, and once more to see which lines run (if `look`)."""
        known = len(self.tools)
        with ThreadPoolExecutor(2) as pool:
            try:
                plain = pool.submit(self._first_run)
                plain.add_done_callback(self._limit)
                if self.jobs == 1 or any(tool.seeds for tool in self.tools):
                    plain.result()
                traced = pool.submit(self._trace) if look else None
                outcome, seconds = plain.result()
                again, hits = traced.result() if traced else (None, [])
            except BaseException:
                self.stop()
                raise
        if look and again is None and len(self.tools) > known:
            again, hits = self._trace()
        if again is not None:
            # When a test brings all of them down, such as by a port that the other run has,
            # nothing says that there are more.
            if self._missing(outcome, again) and (third := self._tests_again()):
                self._add_missing(outcome, third)
            if self._missing(again, outcome):
                second, more = self._trace()
                if second and len(self._missing(second, outcome)) < len(
                    self._missing(again, outcome)
                ):
                    again, hits = second, more
        if not outcome.passed - {check.name for check in self.checks}:
            tail = self._broken or _end(outcome.log)
            raise ZavorraError(
                f"no test passes on the change as it is, so none can judge it\n{tail}"
            )
        if look and again is None and self._dark:
            self._say("zavorra: could not tell which lines the tests run: all of them count as run")
        if again is None and look and any(tool.knows_tests for tool in self.tools):
            again = self._tests_again()
        if again is not None:
            self._compare(outcome, again)
        self._where = outcome.units
        self.also = {check.name for check in self.checks}
        self.also |= {test for test in outcome.passed if test.endswith((" > (package)", QUIET))}
        self._bad |= outcome.failed
        self._good[()] |= outcome.passed
        self._baseline = Baseline(
            frozenset(outcome.passed),
            seconds,
            frozenset(),
            len(outcome.skipped),
            len(outcome.failed),
            frozenset(
                os.path.realpath(path)
                for number, tool in enumerate(self.tools)
                for path in tool.test_files({u for n, u in outcome.units.values() if n == number})
            ),
            times=outcome.times,
        )
        if look:
            self._note(self._baseline, outcome, hits)
        return self._baseline

    def _missing(self, outcome: Outcome, other: Outcome) -> set[tuple[int, str]]:
        """Units that are only in the other, where they pass."""
        passed = other.passed - {check.name for check in self.checks}
        return {other.units[test] for test in passed} - set(outcome.units.values())

    def _add_missing(self, outcome: Outcome, other: Outcome) -> None:
        there = set(outcome.units.values())
        new = {test for test, unit in other.units.items() if unit not in there}
        outcome.units |= {test: other.units[test] for test in new}
        outcome.times |= {test: other.times[test] for test in new if test in other.times}
        outcome.passed |= new & other.passed
        outcome.failed |= new & other.failed
        outcome.skipped |= new & other.skipped

    def _limit(self, plain: Future[tuple[Outcome, float]]) -> None:
        if not plain.cancelled() and plain.exception() is None:
            self._timeout = max(MIN_TIMEOUT, 5 * plain.result()[1])
            self._patience = max(self._timeout, 3 * (time.monotonic() - self._started))

    def prepare(self, base: Mapping[Path, str], tries: int) -> None:
        """Every run starts from nothing, so there is nothing to build."""
        if self._switched is not None:
            self._switched.gone = self._gone(base)

    def lost(self) -> frozenset[str]:
        return frozenset()

    def is_fast(self, sources: Mapping[Path, str]) -> bool:
        return self._baseline is not None and self._baseline.seconds < FAST

    def passes(
        self, sources: Mapping[Path, str], tests: frozenset[str], inside: bool = True
    ) -> bool:
        return not self.failing(sources, tests, stop=True)

    def failing(
        self, sources: Mapping[Path, str], tests: frozenset[str], stop: bool = False, *,
        seed: str = SEED, whole: bool = False,
    ) -> frozenset[str]:  # fmt: skip
        """The tests that do not pass, or are not there any more. `stop`: at the first one.

        With `whole`, nothing that was built before is used.
        """
        whole = whole and seed == SEED  # another one only tells what is left to chance
        if stop and self._lessons.fails(self._by_path(sources)):
            self._last.reasons = frozenset(self.also)
            return tests
        switched = self._switched if stop and not whole else None
        if all(tool.builds_fast for tool in self.tools):
            switched = None
        asked = self._without(switched, sources, tests) if switched else None
        if asked and (failing := tests - asked.passed):
            self._note_failing(asked, failing, tests)
            return failing
        started = time.monotonic()
        outcome = self._run(sources, tests & self._builds if asked else tests, stop, whole)
        if asked:
            failing = tests if outcome.failed else frozenset()
            self._note_failing(outcome, failing, tests)
            return failing
        if switched and outcome.built:
            switched.tried.append(time.monotonic() - started)
        failing = tests - outcome.passed
        if whole and failing:
            self._quick = False
        self._good[self._key(sources)] |= outcome.passed
        self._note_failing(outcome, failing if stop else frozenset(), tests)
        return failing

    @property
    def _builds(self) -> frozenset[str]:
        """What says by itself whether all of it compiles."""
        return frozenset(check.name for check in self.checks if check.first)

    def _note_failing(
        self, outcome: Outcome, failing: frozenset[str], tests: frozenset[str]
    ) -> None:
        self._last.reasons = frozenset(outcome.failed & tests if outcome.ended else ())
        if failing and outcome.ended and outcome.built:
            blamed = sorted(failing & (outcome.failed or failing))[:5]
            self._blamed.update(blamed)
            if len(blamed) < 5:  # or something has gone wrong in all of them
                self._recent = [*blamed, *(t for t in self._recent if t not in blamed)][:100]

    def seen_failing(self, sources: Mapping[Path, str], tests: frozenset[str]) -> frozenset[str]:
        return self.failing(sources, tests)

    def still_failing(self, sources: Mapping[Path, str], tests: frozenset[str]) -> frozenset[str]:
        """Those that fail twice. One that has passed with the same `sources` does not."""
        failing = tests - self._good[self._key(sources)]
        for _ in range(2):
            failing = failing and self.failing(sources, failing)
        return failing

    def unsteady(
        self, tests: frozenset[str], seed: str = SEED
    ) -> tuple[frozenset[str], frozenset[str]]:
        """Which of `tests` do not pass on the change as it is, and which are not even there."""
        outcome = self._run({}, tests)
        if not outcome.ended:
            return frozenset(), frozenset()
        gone = tests - outcome.passed - outcome.failed
        found = set(outcome.units.values())
        if self._select_less({self._where[t] for t in gone if t in self._where} - found):
            return self.unsteady(tests, seed)
        failing = tests - outcome.passed - gone
        self._bad |= failing | gone
        return failing, gone

    def _select_less(self, empty: set[tuple[int, str]]) -> bool:
        """These units had tests with all the others, and have none alone: never run them so."""
        numbers = {number for number, _ in empty}
        tools = [tool for n, tool in enumerate(self.tools) if n in numbers and tool.selects]
        for tool in tools:
            tool.selects = False
            self._say(f"zavorra: {tool.name} cannot run some tests alone: slower")
        return bool(tools)

    def blamed(self) -> frozenset[str]:
        blamed, self._blamed = frozenset(self._blamed), set()
        return blamed

    def reasons(self) -> frozenset[str]:
        """What failed in the last try of this thread, as far as it is known."""
        reasons: frozenset[str] = getattr(self._last, "reasons", frozenset())
        return reasons

    def interrupt(self) -> None:
        with self._lock:
            for process in self._running:
                _kill(process)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for process in self._running:
                _kill(process)

    @property
    def stopped(self) -> bool:
        return self._stopped

    def close(self) -> None:
        self.stop()
        for server in self._servers or ():
            _kill(server)
        for tool in self.tools:
            tool.end()
        for live in self._live.values():
            live.close()
        if os.name == "nt":
            for place in self._places:
                place.unlock()
        remove(self._temporary)
        remove(self._scratch)

    def sees(self, files: Sequence[CodePieces]) -> list[CodePieces]:
        """The files that something looks at: with nonsense in them, something has to fail."""
        with ThreadPoolExecutor(self.jobs) as pool:
            return [
                parts
                for parts, seen in zip(files, pool.map(self._is_seen, files), strict=True)
                if seen
            ]

    def _is_seen(self, parts: CodePieces) -> bool:
        broken = {parts.file.path: f"{parts.file.source}\n)]}} this is not code {{[(\n"}
        assert self._baseline is not None
        checks = frozenset(check.name for check in self.checks if check.first)
        return bool(self.failing(broken, checks or self._baseline.passed))

    # Statements that are off, in place of a build

    def _without(
        self, switched: Switched, sources: Mapping[Path, str], tests: frozenset[str]
    ) -> Outcome | None:
        """How the tests go with statements off, when that is enough to know how they go without.

        When they pass, it is still to see whether it can be built: the run at the end is a real
        one, and if that fails this is not taken for an answer any more.
        """
        board, mine = switched.board, tests & switched.passed
        if not mine or not switched.is_worth_it():
            return None
        gone = self._gone(sources)
        if not (off := board.choose(gone, switched.gone)):
            return None
        if not switched.lock.acquire(timeout=switched.patience):
            return None
        try:
            started = time.monotonic()
            outcome = self._with_off(switched, off, mine)
            failing = mine - outcome.passed
            if failing:
                tells = self._is_fine(switched, failing & outcome.failed or failing)
            else:
                switched.fine[off] |= mine
                outcome.passed |= {check.name for check in self.checks}
                seen = self._quick and bool(tests & self._builds) and tests <= outcome.passed
                tells = seen and board.covers(gone)
            switched.asked.append((time.monotonic() - started, tells))
        finally:
            switched.lock.release()
        return outcome if tells else None

    def _is_fine(self, switched: Switched, failing: frozenset[str]) -> bool:
        """Whether some of these pass with only that off which is known not to be needed."""
        base = switched.board.off(switched.gone)
        if not base or failing & switched.fine[base]:
            return True
        some = frozenset(sorted(failing)[:LIKELY])
        switched.fine[base] |= self._with_off(switched, base, some).passed
        if failing & switched.fine[base]:
            return True
        sound = {n for off, tests in switched.fine.items() if off < base and tests for n in off}
        switched.board.broken |= base - sound or base
        return False

    def _with_off(self, switched: Switched, off: Set[int], tests: frozenset[str]) -> Outcome:
        extra = {OFF: ",".join(map(str, sorted(off)))}
        likely = self._likely(tests)
        for some in (likely, tests) if likely else (tests,):
            units = {self._where[test] for test in some}
            outcome = self._some_tests(switched.place, units, some, True, self._quick, extra)
            if some - outcome.passed:
                break
        return outcome

    def _gone(self, sources: Mapping[Path, str]) -> dict[Path, set[int]]:
        """The lines with code that are blank in `sources`."""
        found: dict[Path, set[int]] = {}
        for parts in self.files:
            source = sources.get(parts.file.path)
            if source is not None and source != parts.file.source:
                lines = source.split("\n")
                found[self._real(parts.file.path)] = {
                    n for n in parts.code if n <= len(lines) and not lines[n - 1].strip()
                }
        return found

    # How the tests run

    def _first_run(self) -> tuple[Outcome, float]:
        """All the tests. Of the checks, those that go well are for the tries, too."""
        with self._workspace() as place:
            for number, tool in enumerate(self.tools):
                self._ready(place, number, tool)
            self._write(place, {})
            for number, tool in enumerate(self.tools):
                for choice in tool.checks:
                    self._choose(place, number, choice)
            started = time.monotonic()
            outcome = self._tests(place, None, False, {})
            self._look_above(place, outcome)
            seconds = time.monotonic() - started
            failed = outcome.failed - self._bad
            if failed and len(failed) < len(outcome.passed):  # now and then, or always?
                units = {outcome.units[test] for test in failed}
                again = self._tests(place, units, False, {})
                outcome.passed |= failed & again.passed
                outcome.failed -= again.passed
                self._add_missing(outcome, again)
            for number, tool in enumerate(self.tools):
                if self._goes_directly(place, number, outcome):
                    continue
                if tool.selects and not self._selects(place, number, outcome):
                    tool.selects = False
                    self._say(f"zavorra: {tool.name} cannot run some tests alone: slower")
        for number, check in ((self._where[c.name][0], c) for c in self.checks):
            outcome.passed.add(check.name)
            outcome.units[check.name] = (number, "")
        return outcome, seconds

    def _look_above(self, place: Workspace, outcome: Outcome) -> None:
        """Where the tool of a package finds no test, the one of a folder above it may."""
        for number, tool in enumerate([*self.tools]):
            used = {number for number, _ in outcome.units.values()}
            other = tool.above()
            if number in used or not tool.knows_tests or not (other or len(self.tools) > 1):
                continue
            again = self._tests(place, {(number, "")}, False, {})
            if again.units:
                self._add_missing(outcome, again)
                continue
            self._idle.add(number)
            while other and all(other.directory != tool.directory for tool in self.tools):
                self.tools.append(other)
                more = self._tests(place, {(len(self.tools) - 1, "")}, False, {})
                self._add_missing(outcome, more)
                outcome.log += more.log
                if more.units:
                    break
                self._idle.add(len(self.tools) - 1)
                other = other.above()
            if any(self._own(parts) == number for parts in self.files):
                place_of_it = tool.directory.relative_to(self.root).as_posix()
                tail = _first([again.log])
                self._say(f"zavorra: {tool.name} finds no test in {place_of_it}{tail}")

    def _own(self, parts: CodePieces) -> int | None:
        """The tool of the package that a file is in."""
        path = self._real(parts.file.path)
        found = [
            (len(tool.directory.parts), number)
            for number, tool in enumerate(self.tools)
            if path.is_relative_to(self._real(tool.directory))
        ]
        return max(found)[1] if found else None

    def _tests_again(self) -> Outcome | None:
        """All the tests once more."""
        with self._workspace() as place:
            for number, tool in enumerate(self.tools):
                self._ready(place, number, tool)
            self._write(place, {})
            for check in (check for check in self.checks if check.builds):
                tool = self.tools[self._where[check.name][0]]
                self._execute([*check.command], tool, place.path, {}, None)
            outcome = self._tests(place, None, False, {})
        return outcome if outcome.ended else None

    def _goes_directly(self, place: Workspace, number: int, outcome: Outcome) -> bool:
        """Whether most tries can do without the tool: each test has to go as it did with it."""
        tool = self.tools[number]
        if not outcome.ended or not tool.get_ready(place.path, self._temporary):
            return False
        expected: dict[str, set[str]] = defaultdict(set)
        found: dict[str, set[str]] = defaultdict(set)
        for test in outcome.passed:
            if outcome.units[test][0] == number:
                expected[outcome.units[test][1]].add(test)
        again = self._tests(place, {(number, unit) for unit in expected}, False, {}, True)
        for test in again.passed:
            found[again.units[test][1]].add(test)
        return tool.agrees(expected, found)

    def _selects(self, place: Workspace, number: int, outcome: Outcome) -> bool:
        """Whether the tests of a few units are all there when only those units run."""
        units: dict[tuple[int, str], set[str]] = defaultdict(set)
        for test in outcome.passed:
            if outcome.units[test][0] == number:
                units[outcome.units[test]].add(test)
        if len(units) < 2 or "" in {name for _, name in units}:
            return True
        names = sorted(units)
        some = set(names[:: -(-len(names) // SAMPLE)])
        again = self._tests(place, some, False, {})
        found = Counter(unit for test, unit in again.units.items() if test not in again.skipped)
        return all(
            units[unit] <= again.passed | again.failed or len(units[unit]) <= found[unit]
            for unit in some
        )

    def _choose(self, place: Workspace, number: int, choice: list[Check]) -> None:
        """The first of these checks that goes well, or else one that tells its errors."""
        logs = []
        for check in choice:
            if check.live:
                live = Live(check.command, self.tools[number].directory)
                known = live.ask({}, None)
                logs.append("")
                if known is None:
                    continue
                self._live[check.name], self._errors[check.name] = live, known
                break
            code, log = self._execute(
                [*check.command], self.tools[number], place.path, {}, None, keeps=check.keeps
            )
            logs.append(log)
            if code == 0:
                break
        else:
            errors = [_told(c, log, place) for c, log in zip(choice, logs, strict=True)]
            told = [(c, known) for c, known in zip(choice, errors, strict=True) if known]
            name = choice[0].name
            if choice[0].builds:
                self._broken = f"{name}:\n{_end(logs[0])}"
                if not told:  # the tests would run what was built before, whatever changes
                    raise ZavorraError(f"this fails on the change as it is: {self._broken}")
            if not told:
                self._say(f"zavorra: not used, since it fails as it is: {name}{_first(logs)}")
                return
            check, self._errors[told[0][0].name] = told[0]
        self.checks.append(check)
        self._where[check.name] = (number, "")

    def _trace(self) -> tuple[Outcome | None, list[tuple[Path, frozenset[int], int, str | None]]]:
        """Run everything with probes in the code. Returns what each unit of tests has run."""
        left = [parts for parts in self.files if any(tool.traces(parts) for tool in self.tools)]
        outcome: Outcome | None = None
        for _ in range(4):
            if not (left := [parts for parts in left if parts.probes]):
                break
            outcome, hits = self._trace_some(left)
            if outcome is not None and not outcome.ended:
                break
            if outcome is None or outcome.passed:
                return outcome, hits
            # A file cannot have probes, for some reason that the log tells.
            log = outcome.log
            wrong = {parts for parts in left if parts.file.path.name in log}
            left = [parts for parts in left if parts not in wrong]
            if not wrong:
                break
        self._dark = outcome is not None
        return None, []

    def _trace_some(
        self, some: list[CodePieces]
    ) -> tuple[Outcome | None, list[tuple[Path, frozenset[int], int, str | None]]]:
        board = Board()
        for parts in some:
            if next(tool for tool in self.tools if tool.traces(parts)).asks(parts):
                board.add(self._real(parts.file.path), parts)
        folder = Path(tempfile.mkdtemp(dir=self._temporary))
        if self._switched is not None:
            self._free.put(self._switched.place)
            self._switched = None
        with self._workspace() as place:
            for number, tool in enumerate(self.tools):
                self._ready(place, number, tool)
            root = place.path
            for count in range(BUILDS):
                remove(folder)
                folder.mkdir()
                sources, probes, files = self._with_probes(some, board)
                if not sources:
                    return None, []
                env: dict[str, str] = {}
                for number, traced in files.items():
                    helpers = self.tools[number].helpers(traced)
                    sources |= {self._real(path): text for path, text in helpers.items()}
                    env |= self.tools[number].tracing(folder)
                outcome = self._build_and_run(place, sources, env)
                if board.is_empty or self._is_built(outcome):
                    break
                board.refuse(outcome.log if count < BUILDS - 2 else "")
            if not outcome.passed:
                return outcome, []
            if not board.is_empty:
                self._switched = Switched(place, board, {*outcome.passed})
        self.traced = {parts.file.path for traced in files.values() for parts in traced}
        found: set[tuple[int, int, str | None]] = set()
        keys: dict[tuple[int, str], str | None] = {}
        for path in sorted(folder.iterdir()):
            for line in path.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]:
                probe, _, key = line.partition("\t")
                if not probe.isdigit() or int(probe) >= len(probes):
                    continue
                for number in files:
                    if (number, key) not in keys:
                        keys[number, key] = self.tools[number].unit_of(root, key)
                    found.add((int(probe), number, keys[number, key]))
        shutil.rmtree(folder, ignore_errors=True)
        return outcome, [(*probes[n], number, unit) for n, number, unit in found]

    def _with_probes(
        self, some: list[CodePieces], board: Board
    ) -> tuple[dict[Path, str], list[tuple[Path, frozenset[int]]], dict[int, list[CodePieces]]]:
        """The sources, the file and the lines of each probe, and the files of each tool."""
        sources: dict[Path, str] = {}
        probes: list[tuple[Path, frozenset[int]]] = []
        files: dict[int, list[CodePieces]] = defaultdict(list)
        for parts in some:
            path = self._real(parts.file.path)
            number, tool = next(
                (n, tool) for n, tool in enumerate(self.tools) if tool.traces(parts)
            )

            def around(texts: Texts, path: Path = path, asks: str = tool.asks(parts)) -> Texts:
                return board.around(path, texts, asks)

            source = tool.instrument(parts, len(probes), around)
            if not parts.can_read(source):
                board.drop(path)
                source = tool.instrument(parts, len(probes))
            if parts.can_read(source):
                sources[path] = source
                files[number].append(parts)
                probes += [(parts.file.path, probe.lines) for probe in parts.probes]
        return sources, probes, files

    def _build_and_run(
        self, place: Workspace, sources: Mapping[Path, str], env: Mapping[str, str]
    ) -> Outcome:
        self._write(place, sources)
        for tool in self.tools:
            for check in (c for choice in tool.checks for c in choice[:1] if c.builds):
                command = [*check.command, *tool.relaxed]
                code, log = self._execute(command, tool, place.path, {}, None)
                if code != 0:
                    return Outcome(log=log)
        return self._tests(place, None, False, env)

    def _is_built(self, outcome: Outcome) -> bool:
        """Whether all the tests could run: some can be in a package that compiles."""
        signs = [tool.unbuilt for tool in self.tools if tool.unbuilt]
        return bool(outcome.passed) and not any(
            re.search(sign, outcome.log, re.MULTILINE) for sign in signs
        )

    def _compare(self, outcome: Outcome, again: Outcome) -> None:
        """Tests with another name each time count together: as many have to pass."""
        names: dict[tuple[int, str], set[str]] = defaultdict(set)
        for test, unit in again.units.items():
            names[unit].add(test)
        renamed: dict[tuple[int, str], set[str]] = defaultdict(set)
        for test, unit in outcome.units.items():
            if test not in again.units and names[unit] - outcome.units.keys():
                renamed[unit].add(test)
        for unit, tests in renamed.items():
            if tests & outcome.failed:
                self._bad_units.add(unit)
            for test in tests:
                del outcome.units[test]
            if passed := tests & outcome.passed:
                start = f"{unit[1]} > " if unit[1] else ""
                name = f"{start}{len(passed)} tests with another name each time"
                self._renamed[unit] = (name, len(passed), len(tests & outcome.failed))
            outcome.passed -= tests
            outcome.failed -= tests
        self._stable = set(outcome.units)
        for unit, (name, _, _) in self._renamed.items():
            outcome.passed.add(name)
            outcome.units[name] = unit

    def _count(self, outcome: Outcome) -> None:
        """How the tests with another name each time went."""
        for unit, (name, passed, failed) in self._renamed.items():
            new = {t for t, where in outcome.units.items() if where == unit} - self._stable
            if new:
                fine = len(new & outcome.passed) >= passed and len(new & outcome.failed) <= failed
                (outcome.passed if fine else outcome.failed).add(name)
        for unit, (name, _, _) in self._renamed.items():
            if name in outcome.passed | outcome.failed:
                outcome.units[name] = unit

    def _note(
        self,
        baseline: Baseline,
        outcome: Outcome,
        hits: list[tuple[Path, frozenset[int], int, str | None]],
    ) -> None:
        """Write down in the baseline which lines run, and in which tests."""
        checks = {check.name for check in self.checks}
        tests: dict[tuple[int, str | None], set[str]] = defaultdict(set)
        for test in outcome.passed - checks:
            number, name = outcome.units[test]
            tests[number, name].add(test)
            tests[number, None].add(test)
        reached: dict[tuple[str, int], set[tuple[int, str | None]]] = defaultdict(set)
        loaded = set()
        for path, lines, number, unit in hits:
            real = os.path.realpath(path)
            loaded.add(real)
            baseline.ran.setdefault(real, set()).update(lines)
            mine = [(number, unit)]
            if unit is not None and mine[0] not in tests and " " in unit:
                start = f"{unit.split(' ')[0]} "
                mine = [u for u in tests if u[0] == number and (u[1] or "").startswith(start)]
            if not any(u in tests for u in mine):
                # The tool of another package, whose tests use this one?
                mine = [(other, unit) for other in range(len(self.tools)) if (other, unit) in tests]
            if not mine or unit is None:  # it can be any
                mine = [u for u in tests if u[1] is None]
            for line in lines:
                reached[real, line].update(mine)
        units = {of_it for _, of_it in outcome.units.values()}
        together: dict[frozenset[tuple[int, str | None]], set[str]] = {}
        unknown: list[CodePieces] = []
        working = {number for number, _ in tests}
        tested = {  # where the tools work that have tests of their own, or those above them
            number
            for number, tool in enumerate(self.tools)
            for other in working
            if tool.directory.is_relative_to(self.tools[other].directory)
        }
        for parts in self.files:
            real = parts.file.real
            if parts.file.path not in self.traced:
                if self._own(parts) is None or self._own(parts) in tested:
                    unknown.append(parts)
            elif real not in loaded:
                if any(tool.covers(parts.file.path, units) for tool in self.tools):
                    unknown.append(parts)
                continue
            else:
                baseline.ran[real] |= parts.outside
        seen = {parts.file.path for parts in self.sees(unknown)} if unknown else set()
        for parts in self.files:
            real = parts.file.real
            if parts.file.path in seen:
                loaded.add(real)
                if parts.file.path not in self.traced:
                    baseline.ran[real] = set(parts.code)
                else:
                    baseline.ran.setdefault(real, set()).update(parts.outside)
            if real not in loaded:
                continue
            for line in range(1, len(parts.file.lines) + 1):
                key = frozenset(reached.get((real, line), ()))
                if parts.file.path in seen and parts.file.path not in self.traced:
                    key = frozenset((number, None) for number in range(len(self.tools)))
                if key not in together:
                    together[key] = checks.union(*(tests[unit] for unit in key))
                if together[key]:
                    baseline.tests[real, line] = together[key]
            for own, below in parts.heads if parts.file.path in self.traced else ():
                # That a function is there is seen when the file loads, by any test.
                found = {test for line in below for test in baseline.tests.get((real, line), ())}
                for line in own:
                    if any(unit is None for _, unit in reached.get((real, line), ())):
                        baseline.tests[real, line] = found
        baseline.loaded = frozenset(loaded)

    def _run(
        self, sources: Mapping[Path, str], tests: frozenset[str], stop: bool = False,
        whole: bool = False,
    ) -> Outcome:  # fmt: skip
        with self._workspace() as place:
            outcome = self._run_in(place, sources, tests, stop, whole)
            if stop and tests - outcome.passed and not any(self._errors.values()):
                for tool in self.tools:
                    folder = tool.where(place.path)
                    self._lessons.learn(self._by_path(sources), outcome.log, place.path, folder)
            return outcome

    def _run_in(
        self, place: Workspace, sources: Mapping[Path, str], tests: frozenset[str], stop: bool,
        whole: bool,
    ) -> Outcome:  # fmt: skip
        units: set[tuple[int, str]] | None = None
        checks = [check for check in self.checks if check.name in tests or check.first]
        mine = tests - {check.name for check in self.checks}
        if all(test in self._where for test in mine):
            units = {self._where[test] for test in mine}
        for number, tool in enumerate(self.tools):
            self._ready(place, number, tool)
        self._write(place, sources, whole)
        quick = self._quick and not whole
        outcome = Outcome()
        implied = {
            check.name for check in checks
            if mine and self.tools[self._where[check.name][0]].implies(check, quick)
        }  # fmt: skip
        before = [c for c in checks if self._is_first(c) and c.name not in implied]
        for check in before:
            if not (stop or not mine or check.builds):
                continue
            fine = self._goes_well(place, check, sources, outcome, quick)
            if not fine and (stop or check.builds):
                outcome.built = False
                return outcome
        if mine:
            likely = self._likely(mine) if stop and units is not None else frozenset()
            if likely:
                some = {self._where[t] for t in likely}
                ran = self._some_tests(place, some, likely, stop, quick)
                if likely - ran.passed:
                    ran.failed |= outcome.failed
                    return ran
            ran = self._some_tests(place, units, mine, stop, quick)
            ran.passed |= outcome.passed
            ran.failed |= outcome.failed
            outcome = ran
            if units is not None:
                self._doubt(place, sources, units, outcome, quick)
            if stop and mine - outcome.passed:
                return outcome
        outcome.passed |= implied - outcome.failed
        for check in checks:
            if check.name not in outcome.passed | outcome.failed:
                self._goes_well(place, check, sources, outcome, quick)
        return outcome

    def _some_tests(
        self, place: Workspace, units: set[tuple[int, str]] | None, tests: frozenset[str],
        stop: bool, quick: bool, extra: Mapping[str, str] = MappingProxyType({}),
    ) -> Outcome:  # fmt: skip
        """`tests`, and what runs with them. With `stop`, up to the first of them that fails."""
        halts = stop and self._halts and not self._shares(units, tests)
        wanted = self._only(tests) if stop else frozenset[str]()
        outcome = self._tests(place, units, halts, extra, quick, wanted)
        self._count(outcome)
        if halts and outcome.ended and outcome.failed and not outcome.failed & tests:
            if tests <= outcome.passed:
                return outcome
            self._halts = False  # one that fails anyway has kept the others from running
            outcome = self._tests(place, units, False, extra, quick)
            self._count(outcome)
        return outcome

    def _only(self, tests: frozenset[str]) -> frozenset[str]:
        """Those that nobody can take for another one that may fail anyway."""
        others = {_name(test) for test in (self._where.keys() | self._bad) - tests}
        return frozenset(_name(test) for test in tests) - others

    def _likely(self, tests: frozenset[str]) -> frozenset[str]:
        """Some that fail more often than not, when all of `tests` take much longer."""
        base = self._baseline
        if base is None or not all(tool.selects for tool in self.tools):
            return frozenset()
        if all(tool.hurries for tool in self.tools):  # no need for a run of their own
            return frozenset()
        start, each = self._costs()
        cost = sum(base.times.get(test, each) for test in tests)
        likely = frozenset([test for test in self._recent if test in tests][:LIKELY])
        return likely if cost > max(0.5, start) and 3 * len(likely) < len(tests) else frozenset()

    def _first(self, number: int) -> list[tuple[str, str]]:
        """The units and the tests of a tool that failed last."""
        recent = [(*self._where[test], test) for test in self._recent if test in self._where]
        return [(unit, test.removeprefix(f"{unit} > ")) for n, unit, test in recent if n == number][
            :LIKELY
        ]

    def _note_start(self, cases: list[Case], seconds: float) -> None:
        """What a try takes besides its tests. One that ends at a failure says too little."""
        if any(case.seconds for case in cases) and all(case.status != "failed" for case in cases):
            self._start = min(self._start, max(0.0, seconds - sum(c.seconds for c in cases)))

    def _costs(self) -> tuple[float, float]:
        """Seconds to start, and for a test with no time of its own."""
        base = self._baseline
        if base is None:
            return 0.0, 0.0
        known = sum(base.times.values())
        start = min(self._start, max(0.0, base.seconds - known)) if known else 0.0
        return start, 0.0 if known else base.seconds / max(1, len(base.passed))

    def _time_for(self, number: int, units: Iterable[str]) -> float:
        """Seconds after which all the tests in `units` have had more than enough."""
        if self._baseline is None:
            return math.inf
        times, inside = self._baseline.times, set(units)
        tests = {test: unit for test, (n, unit) in self._where.items() if n == number}
        if not any(times.get(test) for test in tests):  # this tool does not tell
            return max(MIN_ALONE, 2 * self._baseline.seconds)
        mine = [test for test, unit in tests.items() if unit in inside]
        start = 0.0 if self.tools[number].compiles else self._costs()[0]
        known = start + sum(times.get(test, 0.0) for test in mine)
        return max(MIN_ALONE, min(6 * known, 2.5 * known + MIN_ALONE))

    def _is_first(self, check: Check) -> bool:
        """Whether to run it before the tests: they need it, or it is much faster."""
        return check.first or (check.name in self._live and self._live[check.name].seconds < 1)

    def _shares(self, units: set[tuple[int, str]] | None, tests: frozenset[str]) -> bool:
        """Whether a test that fails anyway would end a run before those that matter."""
        bad = {self._where[test] for test in self._bad - tests if test in self._where}
        bad |= self._bad_units
        if units is None:
            return bool(bad)
        for number, tool in enumerate(self.tools):
            mine = {unit for n, unit in units if n == number}
            others = {unit for n, unit in bad if n == number}
            if mine and others and (mine & others or _runs_all(tool, mine)):
                return True
            if len(mine) > tool.named and _groups(mine) & _groups(others):
                return True
        return False

    def _differ(self, sources: Mapping[Path, str]) -> dict[Path, str]:
        """Those of `sources` that are not as on disk."""
        real = self._by_path(sources)
        return {path: source for path, source in real.items() if source != self._originals[path]}

    def _goes_well(
        self, place: Workspace, check: Check, sources: Mapping[Path, str], outcome: Outcome,
        quick: bool,
    ) -> bool:  # fmt: skip
        known = self._errors.get(check.name)
        if check.name in self._live:
            errors_now = self._live[check.name].ask(self._differ(sources), self._timeout)
            fine = errors_now is not None and known is not None and errors_now <= known
            (outcome.passed if fine else outcome.failed).add(check.name)
            return fine
        tool = self.tools[self._where[check.name][0]]
        command = [*check.command]
        if quick:
            if check.builds and (wrong := tool.build(place.path)) is not None:
                outcome.log = wrong
                (outcome.failed if wrong else outcome.passed).add(check.name)
                return not wrong
            command = tool.quickly(place.path, command)
        code, outcome.log = self._execute(
            command, tool, place.path, {}, self._timeout, keeps=check.keeps
        )
        fine = code == 0
        if code and known:
            errors = _told(check, outcome.log, place)
            fine = bool(errors) and errors <= known  # none that is new
        (outcome.passed if fine else outcome.failed).add(check.name)
        return fine

    def _doubt(
        self, place: Workspace, sources: Mapping[Path, str], units: set[tuple[int, str]],
        outcome: Outcome, quick: bool,
    ) -> None:  # fmt: skip
        """A tool can say that something is wrong though every test passes.

        It counts when the tool says no such thing of the same tests on the change as it is.
        """
        for number, clean in outcome.clean.items():
            mine = {test for test, (n, _) in outcome.units.items() if n == number}
            if clean or mine & outcome.failed or not mine & outcome.passed:
                continue
            if not sources:
                self._ends_well[number] = False
            elif number not in self._ends_well:
                self._write(place, {})
                same = {unit for unit in units if unit[0] == number}
                before = self._tests(place, same, False, {}, quick)
                self._count(before)
                self._ends_well[number] = before.clean.get(number, False)
            if self._ends_well.get(number, True):
                outcome.failed |= mine & outcome.passed
                outcome.passed -= mine

    def _tests(
        self, place: Workspace, units: set[tuple[int, str]] | None, stop: bool,
        extra: Mapping[str, str], quick: bool = False, wanted: Set[str] = frozenset(),
    ) -> Outcome:  # fmt: skip
        """`wanted`: names of tests. When one of them fails, nothing else has to run."""
        outcome = Outcome()
        self.runs += 1
        twice: set[str] = set()
        for number, tool in enumerate(self.tools):
            some = None if units is None else sorted(u for n, u in units if n == number)
            if some == [] or (some is None and number in self._idle):
                continue
            if some and _runs_all(tool, some):
                some = None
            work = Path(tempfile.mkdtemp(dir=self._temporary))
            workers = os.cpu_count() or 1
            if self._baseline is not None:
                workers = max(1, workers // self.jobs)
            timeout, ending = self._timeout, list[str]()
            tests_end: float | None = None
            if some is not None and timeout:
                tests_end = self._time_for(number, some)
                if tool.compiles:
                    ending = tool.ending(math.ceil(tests_end))
                else:
                    timeout = min(timeout, tests_end)
            clean, logs = True, []
            report = work / "report"
            tool.before(place.path)
            started = time.monotonic()
            commands = (
                tool.directly(place.path, report, some, stop, self._first(number) if stop else [])
                if quick
                else None
            )
            if commands is not None and (wrong := tool.build(place.path)) != "":
                clean, logs, commands = not wrong, [wrong or ""], [] if wrong else None
            if commands is None:
                commands = tool.commands(place.path, report, some, stop, workers)
                if quick:
                    commands = [tool.quickly(place.path, command) for command in commands]
            for command in commands:
                command = [*command, *ending]
                code, log = self._execute(
                    command, tool, place.path, extra, timeout, tests_end, wanted=wanted
                )
                logs.append(log)
                clean = clean and code == 0
                outcome.ended = outcome.ended and code is not None
                if code != 0 and (stop or code is None):
                    break
            outcome.log += "\n".join(logs)
            outcome.clean[number] = clean
            if self._baseline is None:
                place.part_from_yours()
            cases = tool.read(place.path, report, "\n".join(logs))
            if self._baseline is not None and outcome.ended:
                self._note_start(cases, time.monotonic() - started)
            if not tool.knows_tests:
                cases = [Case("", tool.name, "passed" if clean else "failed")]
            for case in cases:
                self._add(outcome, case, number, place.path, twice)
            shutil.rmtree(work, ignore_errors=True)
            if stop and outcome.failed:
                break
        return outcome

    def _add(self, outcome: Outcome, case: Case, number: int, place: Path, twice: set[str]) -> None:
        test = case.id
        for here in (str(place), os.path.realpath(place), place.as_posix()):
            test = test.replace(f"{here}{os.sep}", "").replace(here, ".")
            test = test.replace(here.lstrip("/"), ".")  # as some write it
        test = re.sub(re.escape(str(self._scratch)) + r"/(s|\d+)\b", "/tmp", test)
        kind = {"passed": outcome.passed, "failed": outcome.failed}.get(
            case.status, outcome.skipped
        )
        if test in outcome.units:  # two with the same name: both have to pass
            twice.add(test)
            if case.status != "passed":
                outcome.passed.discard(test)
            elif test not in outcome.passed:
                return
        outcome.units[test] = (number, case.unit)
        outcome.times[test] = outcome.times.get(test, 0.0) + case.seconds
        kind.add(test)

    def _ready(self, place: Workspace, number: int, tool: Toolchain) -> None:
        if number in place.ready:
            return
        place.ready.add(number)
        for command in tool.prepare(place.path):
            code, log = self._execute(command, tool, place.path, {}, None)
            if code != 0:
                tail = "\n".join(log.splitlines()[-15:])
                raise ZavorraError(f"this failed in a copy of the project: {command}\n{tail}")

    def _write(self, place: Workspace, sources: Mapping[Path, str], whole: bool = False) -> None:
        written = place.write(self._by_path(sources), self._originals)
        for tool in self.tools:
            tool.clean(place.path, written, whole)

    @contextlib.contextmanager
    def _workspace(self) -> Iterator[Workspace]:
        with self._lock:
            kept = self._switched is not None
            make = self._free.empty() and self._made < self.jobs + 1 + kept
            self._made += make
            number = self._made
        if make:
            skip = LEFT_OUT_ALWAYS.union(*(tool.skip for tool in self.tools))
            path = self._temporary / f"copy{number}" / self.root.name
            place = Workspace(self.root, path, self._encodings, skip, self._since)
            self._places.append(place)
            if number > 1 and any(tool.seeds for tool in self.tools):
                with self._another() as other:
                    self._seed(place, other)
        else:
            place = self._free.get()
        try:
            yield place
        finally:
            if self._switched is None or self._switched.place is not place:
                self._free.put(place)

    @contextlib.contextmanager
    def _another(self) -> Iterator[Workspace]:
        """One that is there and that nobody uses at this moment."""
        try:
            other = self._free.get_nowait()
        except queue.Empty:
            if self._switched is not None:  # it can be the only one
                with self._switched.lock:
                    yield self._switched.place
                return
            other = self._free.get()
        try:
            yield other
        finally:
            self._free.put(other)

    def _seed(self, place: Workspace, other: Workspace) -> None:
        """Begin with what was built in another copy."""
        for tool in self.tools:
            for name in tool.seeds:
                source, target = tool.where(other.path) / name, tool.where(place.path) / name
                if source.is_dir() and not target.exists():
                    shutil.copytree(source, target, symlinks=True)
        # Maybe built from something else than what is here: these have to look newer.
        for path in other.written:
            with contextlib.suppress(OSError):
                os.utime(place.place(path))

    def _execute(
        self, command: Sequence[str], tool: Toolchain, place: Path, extra: Mapping[str, str],
        timeout: float | None, tests_end: float | None = None, keeps: bool = False,
        wanted: Set[str] = frozenset(),
    ) -> tuple[int | None, str]:  # fmt: skip
        """The exit code, or None when it had to be stopped, and what it said."""
        self._start_servers()
        env = {**environment(), "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0"}
        for name, value in (*tool.environment().items(), *extra.items()):
            env[name] = value.replace("$OLD", env.get(name, "")).strip()
        env.pop("GITHUB_ACTIONS", None)  # some tools would print notes for its log
        folder = tool.folder(place, command)
        env["PWD"] = str(folder)
        here = self._scratch_for(tool, place if keeps else None)
        env |= dict.fromkeys(("TMPDIR", "TMP", "TEMP"), str(here))
        handle, name = tempfile.mkstemp(dir=self._temporary)
        with os.fdopen(handle, "wb") as stream:
            with self._lock:
                if self._stopped:
                    raise ZavorraError("stopped")
                try:
                    process = subprocess.Popen(
                        command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                        stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
                    )  # fmt: skip
                except OSError as error:
                    raise ZavorraError(f"could not run {command[0]}: {error}") from None
                self._running.add(process)
            try:
                starts = re.compile(tool.starts, re.MULTILINE) if tool.starts else None
                told = (Path(name), starts, tests_end) if starts and tests_end else None
                watch = Watch(Path(name), tool.fails, wanted) if tool.fails and wanted else None
                code = self._wait(process, timeout, told, watch)
            finally:
                _kill(process)  # and what it left behind
                if not keeps and not tool.servers():
                    remove(here)
                with self._lock:
                    self._running.discard(process)
        log = Path(name).read_text(encoding="utf-8", errors="replace")
        os.unlink(name)
        if self._stopped:
            raise ZavorraError("stopped")
        log = tool.hear(place, command, _ANSI.sub("", log), code == 0)
        return None if code is not None and code < 0 else code, log

    def _wait(
        self, process: subprocess.Popen[bytes], timeout: float | None,
        told: tuple[Path, re.Pattern[str], float] | None = None, watch: Watch | None = None,
    ) -> int | None:  # fmt: skip
        """The exit code, or None after too long. The first runs have no timeout until one ends.

        `told`: where it says that the tests have started, and the seconds from there. A loop
        without an end can fill the memory too, before its time is over. `watch` ends it, too.
        """
        started = time.monotonic()
        end = math.inf
        while True:
            left = min(started + (timeout or self._patience), end) - time.monotonic()
            if left <= 0:
                return None
            with contextlib.suppress(subprocess.TimeoutExpired):
                return process.wait(min(left, 0.2 if watch else 0.5))
            if watch and watch.has_failed():
                return 1
            used = _memory_of(process.pid)
            if self._baseline is None:
                self._memory = max(self._memory, used)
            elif used > 2 * self._memory + MORE_MEMORY:
                return None
            if told and end == math.inf:
                text = told[0].read_text(encoding="utf-8", errors="replace")
                if told[1].search(_ANSI.sub("", text)):
                    end = time.monotonic() + told[2]

    def _scratch_for(self, tool: Toolchain, keeps: Path | None = None) -> Path:
        """Where a command may leave temporary files: tests that are stopped do not clean up.

        Another one each time, unless there is a server to find there, or what is kept for a copy.
        """
        name = f"k-{keeps.parent.name}" if keeps else str(next(self._scratches))
        path = self._scratch / ("s" if tool.servers() else name)
        path.mkdir(exist_ok=True)
        return path

    def _start_servers(self) -> None:
        with self._lock:
            if self._servers is None:
                self._servers = [
                    subprocess.Popen(
                        command, cwd=tool.directory, stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env={**environment(), "TMPDIR": str(self._scratch_for(tool))},
                        start_new_session=True,
                    )
                    for tool in self.tools
                    for command in tool.servers()
                ]  # fmt: skip

    def _by_path(self, sources: Mapping[Path, str]) -> dict[Path, str]:
        return {self._real(path): source for path, source in sources.items()}

    def _real(self, path: Path) -> Path:
        return path.resolve() if not path.is_relative_to(self.root) else path

    def _key(self, sources: Mapping[Path, str]) -> tuple[tuple[str, str], ...]:
        return tuple(sorted((str(path), text) for path, text in self._differ(sources).items()))


SAMPLE = 5
LEFT_OUT_ALWAYS = frozenset(
    {".next", ".nuxt", ".turbo", ".parcel-cache", "coverage", ".nyc_output"}
)


def _name(test: str) -> str:
    """Without the group that it is in."""
    return test.partition(" > ")[2] or test


def _runs_all(tool: Toolchain, units: Collection[str]) -> bool:
    """Whether it runs everything when it has to run these."""
    return len(units) > tool.most or not tool.selects or "" in units


def _groups(units: Iterable[str]) -> set[str]:
    """Their files, packages or programs."""
    return {unit.split(" ")[0] for unit in units}


def _told(check: Check, log: str, place: Workspace) -> Counter[str]:
    """The errors in what a check said, without the lines, or the copy, that they are in."""
    for copy in (os.path.realpath(place.path), str(place.path)):
        log = log.replace(copy, "")
    found = re.findall(check.errors, log, re.MULTILINE) if check.errors else []
    return Counter(" ".join(each) if isinstance(each, tuple) else each for each in found)


def _end(log: str) -> str:
    return "\n".join(log.splitlines()[-25:])


def _first(logs: list[str]) -> str:
    lines = [line.strip() for log in logs for line in log.splitlines() if line.strip()]
    for sign in (r"error\b[^:]{0,20}: \S", "error", ""):
        if found := next((line for line in lines if re.search(sign, line, re.IGNORECASE)), ""):
            break
    return f" ({found[:120]})" if found else ""


def _memory_of(session: int) -> int:
    """Bytes of all the processes that one has started. Nothing where the system does not say."""
    total = 0
    for path in Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(OSError, ValueError, IndexError):
            fields = path.read_text(errors="replace").rpartition(")")[2].split()
            if int(fields[3]) == session:
                total += int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    return total


def _kill(process: subprocess.Popen[bytes]) -> None:
    if hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False
        )
    process.wait()
