"""Commands that go on for ever, that take all the memory, and what they leave behind."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from zavorra.languages import suite as module
from zavorra.languages.suite import Suite
from zavorra.languages.tools import Command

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
    code = "import os, tempfile; print(tempfile.mkdtemp()); tempfile.mkstemp(); os._exit(0)"
    _, log = execute(suite, code)
    assert log.startswith(str(suite._scratch))
    assert not Path(log.strip()).exists()
    parent = suite._scratch.parent
    suite.close()
    assert not [path for path in parent.iterdir() if path.name.startswith("zv")]
