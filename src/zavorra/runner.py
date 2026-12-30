"""Run the project's tests against a version of the changed files."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from zavorra.errors import ZavorraError

_INJECT = Path(__file__).parent / "inject"
MIN_TIMEOUT = 20.0
MIN_MEMORY = 2 * 1024**3
_PROBE = """
import json, sys
from importlib.util import find_spec
found = [n for n in ("pytest", "xdist", "pytest_cov") if find_spec(n)]
print(json.dumps([list(sys.version_info[:2]), found]))
"""


@dataclass
class Baseline:
    passed: frozenset[str]
    seconds: float
    loaded: frozenset[str]
    skipped: int = 0
    failed: int = 0
    test_files: frozenset[str] = frozenset()  # files that pytest found tests in
    ran: dict[str, set[int]] = field(default_factory=dict)  # file -> lines that ran at all
    tests: dict[tuple[str, int], set[str]] = field(default_factory=dict)


def find_python(directory: Path, root: Path) -> str:
    """The interpreter of the project, which need not be the one Zavorra runs in."""
    if active := os.environ.get("VIRTUAL_ENV"):
        candidates = [Path(active)]
    else:
        candidates = [directory / ".venv", root / ".venv", directory / "venv", root / "venv"]
    for environment in candidates:
        for name in ("bin/python", "Scripts/python.exe"):
            if (environment / name).exists():
                return str(environment / name)
    if find_spec("pytest") is None:  # installed on its own, with pipx or uvx
        return shutil.which("python") or shutil.which("python3") or sys.executable
    return sys.executable


class Runner:
    def __init__(self, directory: Path, python: str, pytest_args: Sequence[str]) -> None:
        self.directory = directory
        self.python = python
        self.pytest_args = list(pytest_args)
        self.runs = 0
        self._timeout: float | None = None
        self._memory = 0
        self._config: list[str] = []
        self._first: dict[str, None] = {}  # tests that failed a try, the latest last
        self._changed_tests: list[str] = []
        self.blamed: set[str] = set()  # every test that made a try fail
        self._running: set[subprocess.Popen[bytes]] = set()
        self._stopped = False
        self._lock = threading.Lock()
        self._temporary = Path(tempfile.mkdtemp(prefix="zavorra-"))
        self._flags = self._probe()

    def stop(self) -> None:
        """End every run, from another thread."""
        with self._lock:
            self._stopped = True
            for process in self._running:
                _kill(process)

    def close(self) -> None:
        shutil.rmtree(self._temporary, ignore_errors=True)

    def _probe(self) -> list[str]:
        try:
            done = subprocess.run(
                [self.python, "-c", _PROBE],
                cwd=self.directory, capture_output=True, text=True, check=False,
            )  # fmt: skip
            version, found = json.loads(done.stdout.splitlines()[-1])
        except (OSError, ValueError, IndexError):
            raise ZavorraError(f"could not run {self.python}") from None
        if version < [3, 12]:
            raise ZavorraError(
                f"{self.python} is Python {version[0]}.{version[1]}; Zavorra needs 3.12 or later"
            )
        if "pytest" not in found:
            raise ZavorraError(
                f"{self.python} has no pytest; choose the project's interpreter with --python"
            )
        flags: list[str] = []
        if "xdist" in found:
            flags.append("-n0")
        if "pytest_cov" in found:
            flags.append("--no-cov")
        return flags

    def baseline(self, files: Iterable[Path], test_files: Iterable[Path] = ()) -> Baseline:
        started = time.monotonic()
        real: dict[str, str | None] = {os.path.realpath(f): None for f in files}
        result, output = self._run(real, None, record=True)
        unknown = re.search(r"unrecognized arguments: (.*)", output)
        if result is None and unknown and set(self._flags) & set(unknown[1].split()):
            # The plugin is installed, and the project turns it off.
            self._flags = [flag for flag in self._flags if flag not in unknown[1].split()]
            started = time.monotonic()
            result, output = self._run(real, None, record=True)
        seconds = time.monotonic() - started
        if result is None or not result["passed"]:
            tail = "\n".join(output.splitlines()[-25:])
            raise ZavorraError(
                f"no test passes on the change as it is, so none can judge it\n{tail}"
            )
        self._timeout = max(MIN_TIMEOUT, seconds * 4 + 1)
        self._memory = max(MIN_MEMORY, result["memory"])
        self._config = ["--rootdir", result["rootdir"]]
        if result["inifile"]:
            self._config += ["-c", result["inifile"]]
        changed = {os.path.realpath(file) for file in test_files}
        self._changed_tests = [
            test
            for test in result["passed"]
            if os.path.realpath(Path(result["rootdir"], test.split("::")[0])) in changed
        ]
        skipped = result["skipped"]
        baseline = Baseline(
            frozenset(result["passed"]),
            seconds,
            frozenset(result["loaded"]),
            skipped,
            len(result["not_passed"]) - skipped,
            frozenset(result["test_files"]),
        )
        for test, hits in result["lines"]:
            for path, line in hits:
                baseline.ran.setdefault(path, set()).add(line)
                if test in baseline.passed:
                    baseline.tests.setdefault((path, line), set()).add(test)
        return baseline

    def passes(self, sources: Mapping[Path, str], tests: frozenset[str]) -> bool:
        """Whether all of `tests` pass with `sources` in place of the files on disk."""
        return not self.failing(sources, tests, stop=True)

    def failing(
        self, sources: Mapping[Path, str], tests: frozenset[str], stop: bool = False
    ) -> frozenset[str]:
        files: dict[str, str | None] = {os.path.realpath(p): s for p, s in sources.items()}
        result, _ = self._run(files, tests, record=False, stop=stop)
        if result is None:
            return tests
        for test in result["not_passed"][:5]:
            self._first.pop(test, None)
            self._first[test] = None
        if stop:
            self.blamed.update([*result["not_passed"][:5], *result["missing"][:5]])
        return tests - frozenset(result["passed"])

    def unsteady(self, tests: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
        """Which of `tests` do not pass on the change as it is, and which are not even there."""
        result, _ = self._run({}, tests, record=False)
        if result is None:
            return frozenset(), frozenset()
        gone = frozenset(result["missing"])
        return tests - frozenset(result["passed"]) - gone, gone

    def _run(
        self,
        files: dict[str, str | None],
        tests: frozenset[str] | None,
        record: bool,
        stop: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        self.runs += 1
        work = Path(tempfile.mkdtemp(dir=self._temporary))
        out = work / "out.json"
        children = work / "children"
        children.mkdir()
        spec = {
            "files": files,
            "tests": None if tests is None else sorted(tests),
            "first": [*reversed(list(self._first)), *self._changed_tests] if stop else [],
            "record": record,
            "memory": self._memory,
            "out": str(out),
            "children": str(children),
        }
        (work / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        path = os.environ.get("PYTHONPATH")
        env = {
            "PYTHONHASHSEED": "0",
            # What Hypothesis learns from broken code is not worth keeping.
            "HYPOTHESIS_STORAGE_DIRECTORY": str(work / "hypothesis"),
            **os.environ,
            "PYTHONPATH": str(_INJECT) + (os.pathsep + path if path else ""),
            "ZAVORRA_SPEC": str(work / "spec.json"),
        }
        command = [
            self.python, "-m", "pytest", "-q", "-p", "zavorra_plugin", *self._config,
            *self._where(tests), *self._flags, f"--maxfail={int(stop)}",
            "-o", f"cache_dir={work / 'cache'}", f"--basetemp={work / 'tmp'}",
        ]  # fmt: skip
        log = work / "log"
        with log.open("wb") as stream:
            with self._lock:
                if self._stopped:
                    raise ZavorraError("stopped")
                process = subprocess.Popen(
                    command, cwd=self.directory, env=env, stdin=subprocess.DEVNULL,
                    stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
                )  # fmt: skip
                self._running.add(process)
            try:
                process.wait(self._timeout)
            except BaseException as error:
                _kill(process)
                if not isinstance(error, subprocess.TimeoutExpired):
                    raise
            finally:
                with self._lock:
                    self._running.discard(process)
        output = log.read_text(encoding="utf-8", errors="replace")
        result = None
        if out.exists():
            result = json.loads(out.read_text(encoding="utf-8"))
            result["lines"] = list(result["lines"].items())
            for child in children.glob("*.json"):
                extra = json.loads(child.read_text(encoding="utf-8"))
                result["lines"].extend(extra["lines"].items())
                result["loaded"].extend(extra["loaded"])
        shutil.rmtree(work, ignore_errors=True)
        return result, output

    def _where(self, tests: frozenset[str] | None) -> list[str]:
        """Collect only the files the tests are in, unless the user chose what to run."""
        if tests is None or self.pytest_args:
            return self.pytest_args
        rootdir = Path(self._config[1])
        files = sorted({test.split("::")[0] for test in tests})
        if len(files) > 200 or not all((rootdir / file).is_file() for file in files):
            return []
        return [str(rootdir / file) for file in files]


def _kill(process: subprocess.Popen[bytes]) -> None:
    if hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.kill()
    process.wait()
