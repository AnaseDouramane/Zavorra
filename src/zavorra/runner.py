"""Run the project's tests against a version of the changed files."""

from __future__ import annotations

import contextlib
import itertools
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
from collections.abc import Iterable, Mapping, Sequence, Set
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from zavorra.changes import environment as for_tests
from zavorra.errors import ZavorraError
from zavorra.remove import remove
from zavorra.server import AVAILABLE, Server

_INJECT = Path(__file__).parent / "inject"
MIN_TIMEOUT = 20.0
MIN_MEMORY = 2 * 1024**3
SEED = "0"  # for the order of sets
PROBE_SECONDS = 1.5  # seconds to look for a call in which a piece matters
PROBE_TESTS = 3  # tests to start from
MAX_WATCH = 60.0  # seconds of tests, too many to run them again and again
WATCHED_TESTS = 500  # more than these say little that is new
_PROBE = """
import json, sys
from importlib.util import find_spec
found = [n for n in ("pytest", "xdist", "pytest_cov", "pytest_randomly") if find_spec(n)]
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
    times: dict[str, float] = field(default_factory=dict)  # test -> seconds
    processor: float = 0.0  # seconds of processor time for all of them
    setup: float = 0.0  # the longest time a test spent on what it needs

    @property
    def collected(self) -> float:
        """Seconds before the first test."""
        return max(0.0, self.seconds - sum(self.times.values()))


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
    def __init__(
        self, directory: Path, python: str, pytest_args: Sequence[str], jobs: int = 1,
        examples: bool = True,
    ) -> None:  # fmt: skip
        self.directory = directory
        self.examples = examples
        self.jobs = jobs
        self.python = python
        self.pytest_args = list(pytest_args)
        self.runs = 0
        self._numbers = itertools.count(1)
        self._baseline: Baseline | None = None
        self._judged: dict[str, list[int]] | None = None  # None: every line is
        self.also: set[str] = set()
        self.blind: list[str] = []  # tests that can look at the files on disk
        self._server: Server | None = None
        self._early: Server | None = None  # does what the other cannot, not as fast
        self._base: dict[str, str | None] = {}  # what the server started with
        self._no_server = not AVAILABLE
        self._cold: frozenset[str] = frozenset()  # tests that a fork gets wrong
        self._lost: frozenset[str] = frozenset()
        self._changed: list[str] = []
        self._timeout: float | None = None
        self._memory = 0
        self._config: list[str] = []
        self._first: dict[str, None] = {}  # tests that failed a try, the latest last
        self._endless: dict[str, None] = {}  # tests that did not come to an end, in a try
        self._changed_tests: list[str] = []
        self._blamed: set[str] = set()  # every test that made a try fail
        self._last = threading.local()  # what each thread has asked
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
            for server in (self._server, self._early):
                if server is not None:
                    server.kill()

    def interrupt(self) -> None:
        """End the runs of this moment, from another thread, as if they had failed."""
        with self._lock:
            for process in self._running:
                _kill(process)
            for server in (self._server, self._early):
                if server is not None:
                    server.interrupt()

    def close(self) -> None:
        for server in (self._server, self._early):
            if server is not None:
                server.close()
        remove(self._temporary)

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
        if "pytest_randomly" in found:
            flags.append("--randomly-seed=1")  # the same order, and the same numbers, each time
        return flags

    def baseline(
        self, files: Iterable[Path], test_files: Iterable[Path] = (),
        judged: Mapping[Path, Set[int]] | None = None,
    ) -> Baseline:  # fmt: skip
        """Run everything once. Of functions without `judged` lines, note only that they ran."""
        if judged is not None:
            self._judged = {os.path.realpath(f): sorted(lines) for f, lines in judged.items()}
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
        self._changed = list(real)
        self._config = ["--rootdir", result["rootdir"]]
        if result["inifile"]:
            self._config += ["-c", result["inifile"]]
        changed = {os.path.realpath(file) for file in test_files}
        self._changed_tests = [
            test
            for test in result["passed"]
            if os.path.realpath(Path(result["rootdir"], test.split("::")[0])) in changed
        ]
        self.blind = sorted(result["blind"])
        skipped = result["skipped"]
        baseline = Baseline(
            frozenset(result["passed"]),
            seconds,
            frozenset(result["loaded"]),
            skipped,
            len(result["not_passed"]) - skipped,
            frozenset(result["test_files"]),
            times=result["seconds"],
            processor=result["processor"],
            setup=result["setup"],
        )
        self._imports = {
            "modules": result["modules"],
            "names": [name for name in result["loaded"].values() if name != "__main__"],
            "path": result["path"],
            "collected": baseline.collected * max(1.0, baseline.processor / seconds),
        }
        self._baseline = baseline
        for names, lines in result["lines"]:
            tests = [name if name in baseline.passed else None for name in names]
            for path, line, numbers in lines:
                baseline.ran.setdefault(path, set()).add(line)
                reached = {test for n in numbers if (test := tests[n]) is not None}
                if reached:
                    baseline.tests.setdefault((path, line), set()).update(reached)
        return baseline

    def prepare(self, base: Mapping[Path, str], tries: int) -> None:
        """Get ready for `tries` tries that all have the changes of `base` in common."""
        if self._no_server or self._baseline is None:
            return
        files = _real(base)
        first = self._server is None
        if self._server is not None:
            if files == self._base or tries < 2:
                return
            if self._fork(self._server, files, None)[0] == "fit":
                return
            self._server.close()
        elif tries < 3 and self.runs < 4:
            return  # over before a server has started
        self._server = self._start(files)
        if self._server is not None and first:
            self._early = self._start({}, early=True)
            self._lost = self._server.missing
            sample = self._sample()
            self.still_failing(base, sample)
            if 2 * len(self._cold) > len(sample):
                self._server.close()
                self._server = None
        self._no_server = self._server is None

    def is_fast(self, sources: Mapping[Path, str]) -> bool:
        """Whether a fork can run these `sources`."""
        self.prepare(sources, 9)
        return (
            self._server is not None and self._fork(self._server, _real(sources), None)[0] == "fit"
        )

    def seen_failing(self, sources: Mapping[Path, str], tests: frozenset[str]) -> frozenset[str]:
        """Those that fail in a fork. One that did not run, or cannot run there, is not one."""
        warm = tests - self._cold
        if self._server is None or not warm:
            return frozenset()
        done, result = self._fork(self._server, _real(sources), warm)
        if done != "ended" or result is None:
            return frozenset()
        return frozenset(result["not_passed"]) & warm

    def _sample(self) -> frozenset[str]:
        """Tests that reach the change, to see whether a fork gives the same result."""
        assert self._baseline is not None
        times = self._baseline.times
        reached = {test for tests in self._baseline.tests.values() for test in tests}
        limit = max(2.0, self._baseline.seconds / 10)
        chosen = set()
        for test in sorted(reached & self._baseline.passed, key=lambda test: times.get(test, 0)):
            limit -= times.get(test, 0)
            if limit < 0:
                break
            chosen.add(test)
        return frozenset(chosen)

    def lost(self) -> frozenset[str]:
        """Tests that were not there any more when the server collected them. Asked once."""
        lost, self._lost = self._lost, frozenset()
        return lost

    def _start(self, files: dict[str, str | None], early: bool = False) -> Server | None:
        assert self._baseline is not None and self._timeout is not None
        work = Path(tempfile.mkdtemp(dir=self._temporary))
        tests = self._baseline.passed
        spec = self._spec(work, files, tests)
        if early:
            spec |= self._imports
        else:
            self._base = files
        command = self._command(tests, work)
        if early:
            command = [self.python, "-m", "zavorra_early"]
        with self._lock:
            if self._stopped:
                raise ZavorraError("stopped")
            server = Server(command, self.directory, self._environment(work), spec, work, self.jobs)
        if server.ready(self._timeout):
            return server
        server.kill()
        server.close()
        return None

    def still_failing(self, sources: Mapping[Path, str], tests: frozenset[str]) -> frozenset[str]:
        """Those of `tests` that fail every time with `sources`, in whatever process."""
        files = _real(sources)
        if self._server is not None and (warm := tests - self._cold):
            failing = self._spread(self._server, files, warm)
            failing = failing and self._spread(self._server, files, failing)
            tests = failing | tests & self._cold
        if not tests:
            return tests
        result, _ = self._run(files, tests, record=False)
        failing = tests if result is None else tests - frozenset(result["passed"])
        if self._server is not None:
            self._cold |= tests - failing
        return failing

    def watch(
        self, sources: Mapping[Path, str], tests: frozenset[str], file: Path, lines: list[int],
        methods: list[str],
    ) -> dict[str, Any] | None:  # fmt: skip
        """All that some functions do in `tests`, or None when a test fails.

        They are those that begin on `lines` of `file`, and the `methods` by their name. Of many
        tests, only some run, from all over the list.
        """
        assert self._baseline is not None
        if len(tests) > WATCHED_TESTS:
            step = len(tests) / WATCHED_TESTS
            in_order = sorted(tests)
            tests = frozenset(in_order[int(n * step)] for n in range(WATCHED_TESTS))
        if sum(self._baseline.times.get(test, 0) for test in tests) > MAX_WATCH:
            return None
        files = _real(sources)
        watch = {"files": {os.path.realpath(file): lines}, "methods": methods}
        marks: dict[str, Any] = {"marks": {}, "work": {}}
        for group in (tests - self._cold, tests & self._cold):
            if not group:
                continue
            result = None
            for server in (self._server if lines else None, self._early):
                if server is not None and group.isdisjoint(self._cold):
                    done, result = self._fork(server, files, group, watch=watch)
                    if done in {"ended", "timeout"}:
                        break
            else:
                result, _ = self._run(files, group, record=False, watch=watch)
            if result is None or not group <= frozenset(result["passed"]):
                return None
            for key, found in marks.items():
                found.update(result[key])
        return marks

    def probe(
        self, sources: Mapping[Path, str], others: Mapping[Path, str], tests: frozenset[str],
        file: Path, about: dict[str, Any],
    ) -> dict[str, Any] | None:  # fmt: skip
        """A call where `sources` and `others` differ, in the function that `about` tells.

        It begins with the calls that the fastest of `tests` make.
        """
        assert self._baseline is not None
        tests -= self._cold
        if not self.examples or self._server is None or not tests:
            return None
        times = self._baseline.times
        some = sorted(tests, key=lambda test: (times.get(test, 0), test))[:PROBE_TESTS]
        probe = {
            **about, "file": os.path.realpath(file), "files": _real(others),
            "seconds": PROBE_SECONDS,
        }  # fmt: skip
        done, result = self._fork(self._server, _real(sources), frozenset(some), probe=probe)
        return result.get("probe") if done == "ended" and result is not None else None

    def _spread(
        self, server: Server, files: dict[str, str | None], tests: frozenset[str]
    ) -> frozenset[str]:
        """The tests that fail in some forks at the same time."""
        jobs = min(self.jobs, len(tests))
        groups = [frozenset(sorted(tests)[n::jobs]) for n in range(jobs)]
        with ThreadPoolExecutor(jobs) as pool:
            done = list(pool.map(lambda group: self._fork(server, files, group), groups))
        passed = {test for _, result in done if result is not None for test in result["passed"]}
        return tests - passed

    def _fork(
        self, server: Server, files: dict[str, str | None], tests: frozenset[str] | None,
        stop: bool = False, watch: dict[str, Any] | None = None,
        probe: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, Any] | None]:  # fmt: skip
        """A try in a fork of the server, or only whether it could do it, without `tests`."""
        assert self._baseline is not None
        work = Path(tempfile.mkdtemp(dir=self._temporary))
        spec = self._spec(work, files, tests or frozenset(), stop)
        spec["watch"], spec["probe"] = watch, probe
        spec["random"] = None if watch or probe else next(self._numbers)
        busy = self._processors() * (10 if watch else 1)  # all that it notes takes time
        times = {test: self._baseline.times.get(test, 0) for test in tests or ()}
        needed = (sum(times.values()) + self._baseline.setup) * (10 if watch else 1)
        if server is self._early:
            needed += self._baseline.collected
            spec["arguments"] = self._command(tests, work, stop)[3:]
        spec["times"] = {test: round(time * busy, 3) for test, time in times.items() if time > 0.01}
        spec["setup"] = self._baseline.setup * busy
        spec["timeout"] = 5 + 10 * needed + (4 * PROBE_SECONDS if probe else 0)
        spec["ask"] = tests is None
        path = work / "spec.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        done = server.ask(path, spec["timeout"])
        if self._stopped:
            raise ZavorraError("stopped")
        self.runs += done in {"ended", "timeout"}
        out = Path(spec["out"])
        result = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        if result is None and (now := work / "now").exists():
            self._endless[now.read_bytes().rstrip(b"\0").decode()] = None
        shutil.rmtree(work, ignore_errors=True)
        return done, result

    def _processors(self) -> float:
        """How many the tests keep busy."""
        assert self._baseline is not None
        return max(1.0, self._baseline.processor / self._baseline.seconds)

    def passes(
        self, sources: Mapping[Path, str], tests: frozenset[str], inside: bool = True
    ) -> bool:
        """Whether all of `tests` pass with `sources` in place of the files on disk.

        `inside` tells that only functions change, which is all that a server can do fast.
        """
        return not self.failing(sources, tests, stop=True, inside=inside)

    def failing(
        self, sources: Mapping[Path, str], tests: frozenset[str], stop: bool = False,
        inside: bool = False, seed: str = SEED, whole: bool = False,
    ) -> frozenset[str]:  # fmt: skip
        """The tests that do not pass.

        With `stop` it is a try: it ends at the first one, and a fork can do it. Otherwise it
        is the last word on them, from a process that has nothing to do with the others.
        """
        files = _real(sources)
        failed: frozenset[str] = frozenset()
        warm = tests - self._cold
        for server in (self._server if inside else None, self._early):
            if server is None or not stop or not warm:
                continue
            done, result = self._fork(server, files, warm, stop)
            if done == "invalid":
                return tests
            if done in {"ended", "timeout"}:
                failed = self._judge(result, warm, stop)
                tests &= self._cold
                if failed or not tests:
                    return failed
                break
        result, _ = self._run(files, tests, record=False, stop=stop, seed=seed)
        return self._judge(result, tests, stop)

    def _judge(
        self, result: dict[str, Any] | None, tests: frozenset[str], stop: bool
    ) -> frozenset[str]:
        self._last.reasons = frozenset()
        if result is None:
            return tests
        self._last.reasons = frozenset(result["not_passed"]) & tests
        for test in result["not_passed"][:5]:
            self._first.pop(test, None)
            self._first[test] = None
        if stop:
            self._blamed.update([*result["not_passed"][:5], *result["missing"][:5]])
        return tests - frozenset(result["passed"])

    def blamed(self) -> frozenset[str]:
        """The tests that made a try fail since the last time this was asked."""
        blamed, self._blamed = frozenset(self._blamed), set()
        return blamed

    def reasons(self) -> frozenset[str]:
        """What failed in the last try of this thread, as far as it is known."""
        reasons: frozenset[str] = getattr(self._last, "reasons", frozenset())
        return reasons

    def unsteady(
        self, tests: frozenset[str], seed: str = SEED
    ) -> tuple[frozenset[str], frozenset[str]]:
        """Which of `tests` do not pass on the change as it is, and which are not even there."""
        result, _ = self._run({}, tests, record=False, seed=seed)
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
        watch: dict[str, Any] | None = None,
        seed: str = SEED,
    ) -> tuple[dict[str, Any] | None, str]:
        self.runs += 1
        work = Path(tempfile.mkdtemp(dir=self._temporary))
        spec = self._spec(work, files, tests, stop, record)
        spec["watch"] = watch
        timeout = self._timeout
        if self._baseline is not None and timeout is not None:
            timeout *= 3 if watch else 1
            spec["cpu"] = timeout * self._processors()
        out, children = Path(spec["out"]), Path(spec["children"])
        (work / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        command = self._command(tests, work, stop)
        env = self._environment(work, seed)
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
                process.wait(timeout)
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
            result["lines"] = [(result["tests"], result["lines"])]
            for told in children.glob("*.lines"):
                for line in told.read_bytes().split(b"\n")[:-1]:
                    test, path, number = json.loads(line)
                    result["lines"].append(([test], [(path, number, [0])]))
            for child in children.glob("*.json"):
                extra = json.loads(child.read_text(encoding="utf-8"))
                result["lines"].append((extra["tests"], extra["lines"]))
                result["loaded"] = extra["loaded"] | result["loaded"]
                result["blind"] = [*extra["blind"], *result["blind"]]
        shutil.rmtree(work, ignore_errors=True)
        return result, output

    def _spec(
        self, work: Path, files: dict[str, str | None], tests: frozenset[str] | None,
        stop: bool = False, record: bool = False,
    ) -> dict[str, Any]:  # fmt: skip
        children = work / "children"
        children.mkdir()
        return {
            "files": files,
            "changed": self._changed,
            "tests": None if tests is None else sorted(tests),
            "first": [*reversed(list(self._first)), *self._changed_tests] if stop else [],
            "last": list(self._endless) if stop else [],
            "maxfail": int(stop),
            "record": record,
            "judged": self._judged if record else None,
            "memory": self._memory,
            "cpu": 0,
            "out": str(work / "out.json"),
            "children": str(children),
        }

    def _environment(self, work: Path, seed: str = SEED) -> dict[str, str]:
        path = os.environ.get("PYTHONPATH")
        return {
            "PYTHONHASHSEED": seed,
            # What Hypothesis learns from broken code is not worth keeping.
            "HYPOTHESIS_STORAGE_DIRECTORY": str(work / "hypothesis"),
            **{name: value for name, value in for_tests().items() if name != "ZAVORRA_PID"},
            "PYTHONPATH": str(_INJECT) + (os.pathsep + path if path else ""),
            "ZAVORRA_SPEC": str(work / "spec.json"),
        }

    def _command(self, tests: frozenset[str] | None, work: Path, stop: bool = False) -> list[str]:
        return [
            self.python, "-m", "pytest", "-q", "-p", "zavorra_plugin", *self._config,
            *self._where(tests), *self._flags, f"--maxfail={int(stop)}",
            *(["--tb=native"] if self._baseline else []),  # much faster, and nobody reads it
            "-o", f"cache_dir={work / 'cache'}", f"--basetemp={work / 'tmp'}",
        ]  # fmt: skip

    def _where(self, tests: frozenset[str] | None) -> list[str]:
        """Collect only the files the tests are in, unless the user chose what to run."""
        if tests is None or self.pytest_args:
            return self.pytest_args
        rootdir = Path(self._config[1])
        files = sorted({test.split("::")[0] for test in tests})
        if len(files) > 200 or not all((rootdir / file).is_file() for file in files):
            return []
        return [str(rootdir / file) for file in files]


def _real(sources: Mapping[Path, str]) -> dict[str, str | None]:
    return {os.path.realpath(path): source for path, source in sources.items()}


def _kill(process: subprocess.Popen[bytes]) -> None:
    if hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.kill()
    process.wait()
