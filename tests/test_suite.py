"""Commands that go on for ever, that take all the memory, and what they leave behind."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from zavorra.languages import suite as module
from zavorra.languages.suite import Outcome, Suite
from zavorra.languages.toolchain import Case
from zavorra.languages.tools import Command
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
