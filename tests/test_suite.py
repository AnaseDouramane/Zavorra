"""Commands that go on for ever, that take all the memory, and what they leave behind."""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from zavorra.changes import ChangedFile, Hunk
from zavorra.languages import suite as module
from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import JAVA
from zavorra.languages.suite import Outcome, Suite, Switched
from zavorra.languages.switches import Board
from zavorra.languages.toolchain import Case, Check, Toolchain
from zavorra.languages.tools import Command
from zavorra.languages.workspace import Workspace
from zavorra.runner import Baseline

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs processes as on Unix")


@pytest.fixture
def suite(tmp_path, monkeypatch):
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    (tmp_path / "project").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp))
    suite = Suite(tmp_path / "project", [], [])
    yield suite
    suite.close()


def execute(suite: Suite, code: str, starts: str = "", **more: float) -> tuple[int | None, str]:
    command = Command(suite.root, suite.root, name="python", line="python", starts=starts)
    return suite._execute(
        [sys.executable, "-c", code], command, suite.root, {}, more.pop("timeout", 60.0), **more
    )


def test_the_time_of_the_tests_starts_when_they_do(suite):
    code = "import time; time.sleep(1); print('Running', flush=True); time.sleep(50)"
    started = time.monotonic()
    assert execute(suite, code, "^Running", tests_end=0.5)[0] is None
    assert 1 < time.monotonic() - started < 20
    code = "import time; time.sleep(1.5); print('Running')"
    assert execute(suite, code, "^Running", tests_end=0.5)[0] == 0


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="needs /proc")
def test_what_takes_all_the_memory_is_stopped(suite, monkeypatch):
    monkeypatch.setattr(module, "MORE_MEMORY", 50_000_000)
    assert execute(suite, "import time; time.sleep(1)")[0] == 0
    assert suite._memory > 0
    suite._baseline = object()
    code = "import time; much = b'x' * 200_000_000; time.sleep(50)"
    started = time.monotonic()
    assert execute(suite, code)[0] is None
    assert time.monotonic() - started < 20


def test_nothing_stays_in_the_temporary_folder(suite):
    code = "import tempfile; tempfile.mkstemp(); print(tempfile.mkdtemp())"
    _, log = execute(suite, code)
    assert log.startswith(str(suite._scratch))
    assert not Path(log.strip()).exists()
    suite.close()
    assert not suite._scratch.exists()


def named(letters: str) -> frozenset[str]:
    return frozenset(f"tests > {letter}" for letter in letters)


def outcome(*passed: str) -> Outcome:
    return Outcome(passed=set(passed), units={test: (0, test) for test in passed})


def test_tests_that_one_run_has_not_seen_are_looked_for(suite, monkeypatch):
    traced = iter([outcome("a", "c"), outcome("a", "b", "c")])
    monkeypatch.setattr(suite, "_first_run", lambda: (outcome("a", "b"), 1.0))
    monkeypatch.setattr(suite, "_trace", lambda: (next(traced), []))
    monkeypatch.setattr(suite, "_tests_again", lambda: outcome("a", "b", "c"))
    assert suite.baseline().passed == {"a", "b", "c"}
    assert next(traced, None) is None


def test_a_try_that_fails_at_once_does_not_say_how_long_one_takes(suite):
    nothing = frozenset()
    suite._baseline = Baseline(frozenset({"a"}), 50.0, nothing, 0, 0, nothing, times={"a": 1.0})
    suite._where = {"a": (0, "a")}
    suite.tools = [Command(suite.root, suite.root, name="python", line="python")]
    suite._note_start([Case("a", "a", "failed", 1.0)], 1.5)
    assert suite._time_for(0, ["a"]) > 100
    suite._note_start([Case("a", "a", "passed", 1.0)], 11.0)
    assert suite._time_for(0, ["a"]) == 2.5 * 11 + module.MIN_ALONE


@dataclass(eq=False)
class Fake(Toolchain):
    """Its tests are the lines of a file, `name status`. It names one of them, or runs all."""

    named: int = 1

    def commands(self, place, report, units, stop, workers):
        names = [unit.split(" ")[1] for unit in units or ()]
        code = (
            "import sys; names, stop = sys.argv[1].split(), sys.argv[2] == 'True'\n"
            "for line in open('tests'):\n"
            "    name, status = line.split()\n"
            "    if not names or name in names: print('test', name, status)\n"
            "    if stop and status == 'failed' and (not names or name in names): break\n"
        )
        names = names if len(names) <= self.named else []
        return [[sys.executable, "-c", code, " ".join(names), str(stop)]]

    def read(self, place, report, log):
        rows = [line.split() for line in log.splitlines() if line.startswith("test ")]
        return [Case(f"tests {name}", name, status, group="tests") for _, name, status in rows]


def test_what_fails_anyway_does_not_end_a_try(suite):
    (suite.root / "tests").write_text("a failed\nb passed\nc passed\n")
    suite.tools = [Fake(suite.root, suite.root)]
    assert suite.baseline(look=False).passed == {"tests > b", "tests > c"}
    runs = suite.runs
    assert suite.passes({}, frozenset({"tests > b", "tests > c"}))
    assert suite.runs == runs + 1


def test_a_try_goes_on_when_a_test_that_nobody_asked_for_ends_it(suite, monkeypatch):
    (suite.root / "tests").write_text("a failed\nb passed\nc passed\n")
    suite.tools = [Fake(suite.root, suite.root)]
    suite.baseline(look=False)
    monkeypatch.setattr(suite, "_shares", lambda units, tests: False)
    assert suite.passes({}, frozenset({"tests > b", "tests > c"}))


def test_nothing_runs_on_after_a_test_that_fails(suite):
    (suite.root / "tests").write_text("a failed\nb passed\nc passed\n")
    tool = Fake(suite.root, suite.root, fails=r"^test ()(\w+) failed")
    suite.tools = [tool]
    suite.baseline(look=False)
    code = (
        "import sys, time\n"
        "for line in ('a failed', 'b failed', 'c passed'):\n"
        "    print('test', line, flush=True); time.sleep(3 if line[0] == 'a' else 50)\n"
    )
    tool.commands = lambda *args: [[sys.executable, "-c", code]]
    started = time.monotonic()
    assert suite.failing({}, named("bc"), stop=True) == named("bc")
    assert 3 < time.monotonic() - started < 20  # `a` fails anyway
    assert suite.reasons() == named("b")


def test_a_name_that_two_tests_have_does_not_end_a_run(suite):
    suite._where = {"one > a": (0, "one"), "two > a": (0, "two"), "one > b": (0, "one")}
    suite._bad = {"one > c"}
    assert suite._only(frozenset(suite._where)) == {"a", "b"}
    assert suite._only(frozenset({"one > a", "one > b", "one > c"})) == {"b", "c"}


def test_a_check_finds_what_it_has_kept(suite):
    code = (
        "import pathlib, tempfile; path = pathlib.Path(tempfile.gettempdir(), 'known')\n"
        "print('known' if path.exists() else 'new'); path.touch()"
    )
    check = Check("check", (sys.executable, "-c", code), keeps=True)
    suite.tools = [Fake(suite.root, suite.root, checks=[[check]])]
    (suite.root / "tests").write_text("a passed\n")
    suite.baseline(look=False)
    outcome = suite._run({}, frozenset({"check"}))
    assert (outcome.passed, outcome.log) == ({"check"}, "known\n")


@dataclass(eq=False)
class Switching(Fake):
    """Its tests pass or fail as its file `answers` says for the switches that are off."""

    def commands(self, place, report, units, stop, workers):
        code = (
            "import os, json\n"
            "off = os.environ.get('ZAVORRA_OFF', '')\n"
            "open('asked', 'a').write(off + '\\n')\n"
            "failing = json.load(open('answers')).get(off, [])\n"
            "for name in 'abc': print('test', name, 'failed' if name in failing else 'passed')\n"
        )
        return [[sys.executable, "-c", code]]


SOURCE = """\
class A { int f(int x) {
    one(x);
    two(x);
    three(x);
    int y = 1;
    return x + y;
} }
"""


@pytest.fixture
def switching(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "A.java").write_text(SOURCE)
    lines = SOURCE.split("\n")
    file = ChangedFile(root / "A.java", "A.java", lines, "utf-8", [Hunk(1, 7, ())])
    parts = CodePieces(file, JAVA)
    tool = Switching(root, root, name="switching")
    suite = Suite(root, [tool], [parts])
    suite._where = {f"tests > {name}": (0, f"tests {name}") for name in "abc"}
    board = Board()
    board.add(suite._real(file.path), parts)
    place = Workspace(root, tmp_path / "copy" / "project", suite._encodings, frozenset(), 0)
    suite._switched = Switched(place, board, {*named("abc")})

    def ask(answers: dict[str, str], *gone: int) -> tuple[frozenset[str] | None, list[str]]:
        (place.path / "answers").write_text(json.dumps(answers))
        (place.path / "asked").unlink(missing_ok=True)
        lines = ["" if n in gone else line for n, line in enumerate(SOURCE.split("\n"), 1)]
        sources = {file.path: "\n".join(lines)}
        told = suite._without(suite._switched, sources, named("abc"))
        asked = place.path / "asked"
        runs = asked.read_text().splitlines() if asked.exists() else []
        return None if told is None else named("abc") - told.passed, runs

    yield suite, ask
    suite.close()


def test_a_test_that_fails_with_a_statement_off_needs_it(switching):
    suite, ask = switching
    assert ask({"1": "b"}, 2) == (named("b"), ["1"])
    assert ask({"1,2": "abc"}, 2, 3) == (named("abc"), ["1,2"])
    assert ask({}, 2) == (None, ["1"])  # nothing says that it can be built without
    suite.checks = [Check("build", ("true",), True)]
    assert suite._without(suite._switched, {}, named("abc")) is None


def test_when_all_pass_it_is_enough_to_build(switching, monkeypatch):
    suite, _ = switching
    suite.checks = [Check("build", ("true",), True)]
    suite._where["build"] = (0, "")
    (suite._switched.place.path / "answers").write_text("{}")
    ran = []

    def run(sources, tests, stop=False, whole=False):
        ran.append(sorted(tests))
        return answers.pop(0)

    monkeypatch.setattr(suite, "_run", run)
    tests = named("abc") | {"build"}
    path = suite.files[0].file.path
    gone = {path: SOURCE.replace("    one(x);", "")}
    answers = [Outcome(passed={"build"}), Outcome(failed={"build"}, built=False)]
    assert suite.failing(gone, tests, stop=True) == frozenset()
    assert suite.failing(gone, tests, stop=True) == tests
    assert ran == [["build"], ["build"]]
    # A name that goes too cannot be off, and then the tests have to run without it.
    both = {path: SOURCE.replace("    one(x);", "").replace("    int y = 1;", "")}
    answers = [Outcome(passed={*tests}), Outcome(passed={*tests})]
    assert suite.failing(both, tests, stop=True) == frozenset()
    suite._quick = False  # the run at the end has shown that this is not to be trusted
    assert suite.failing(gone, tests, stop=True) == frozenset()
    assert ran[2:] == [sorted(tests)] * 2
    suite.tools[0].builds_fast = True
    answers = [Outcome(passed={*tests})]
    (suite._switched.place.path / "answers").write_text('{"1": "a"}')
    assert suite.failing(gone, tests, stop=True) == frozenset()


def test_what_fails_with_less_off_says_nothing(switching):
    suite, ask = switching
    suite._switched.gone = {suite._real(suite.files[0].file.path): {2}}
    assert ask({"1,2": "a", "1": ""}, 2, 3) == (named("a"), ["1,2", "1"])
    assert ask({"1,3": "a"}, 2, 4) == (named("a"), ["1,3"])  # that one is known by now
    suite._switched.fine.clear()
    assert ask({"1,2": "a", "1": "a"}, 2, 3) == (None, ["1,2", "1"])
    assert 1 in suite._switched.board.broken


def test_nobody_waits_longer_than_a_build_takes(switching):
    suite, ask = switching
    switched = suite._switched
    assert switched.patience == module.PATIENCE and switched.is_worth_it()
    switched.asked, switched.tried = [(2.0, True)] * 3, [2.5, 2.5]
    assert switched.patience == 0.5
    with switched.lock:
        assert ask({}, 2) == (None, [])
    switched.asked += [(2.0, False)] * 3
    assert not switched.is_worth_it() and ask({"1": "a"}, 2) == (None, [])
