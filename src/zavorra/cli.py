"""The command line."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import signal
import sys
import threading
import time
from collections.abc import Iterator, Sequence, Set
from pathlib import Path

from zavorra import __version__, last
from zavorra.changes import Change, read_change, read_root
from zavorra.effects import find_effects, find_unused, is_left_behind
from zavorra.errors import ZavorraError
from zavorra.meaning import moved
from zavorra.pieces import FilePieces
from zavorra.report import Result, as_annotations, as_diff, as_json, as_text, summarize
from zavorra.runner import Runner, find_python
from zavorra.search import Search

SLOW = 60.0  # seconds for all the tests
QUIET = 30.0  # seconds without a word, in a log
_CODES = {"bold": "1", "dim": "2"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zavorra",
        description="Find the lines you added that no test needs.",
        epilog="Arguments after -- go to pytest: zavorra -- tests/unit -m 'not slow'",
    )
    parser.add_argument(
        "--base",
        metavar="REF",
        help="judge the changes since REF (default: uncommitted changes, or else the branch)",
    )
    writes = parser.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true", help="take the lines out of your files")
    writes.add_argument("--undo", action="store_true", help="put back what --apply took out")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--diff", action="store_true", help="print the removal as a patch")
    output.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument(
        "--fail-over",
        type=float,
        metavar="PERCENT",
        help="exit with 1 when more than PERCENT of the lines can go",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=min(4, os.cpu_count() or 1),
        help="test runs at the same time (default: %(default)s)",
    )
    parser.add_argument(
        "--minutes",
        type=float,
        metavar="N",
        help="stop after about N minutes, with what was found until then (so does Ctrl-C)",
    )
    parser.add_argument(
        "--fresh", action="store_true", help="search again, though nothing changed since last time"
    )
    parser.add_argument(
        "--no-examples",
        action="store_true",
        help="do not call your functions with arguments that no test gives them",
    )
    parser.add_argument("--python", help="interpreter to run the tests with")
    parser.add_argument("--version", action="version", version=f"zavorra {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    pytest_args: list[str] = []
    if "--" in args:
        split = args.index("--")
        args, pytest_args = args[:split], args[split + 1 :]
    options = _parser().parse_args(args)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")  # code the terminal has no letters for
    with contextlib.suppress(ValueError):  # not in the main thread
        signal.signal(signal.SIGTERM, _interrupt)
    try:
        if options.undo:
            names = last.undo(read_root(Path.cwd()))
            _say(f"zavorra: as before: {_some(names)}")
            return 0
        result = _judge(options, pytest_args)
    except ZavorraError as error:
        print(f"zavorra: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if options.json:  # also with nothing judged: who reads it expects JSON
        print(as_json(result))
    elif not result.judged:
        _say("zavorra: this change adds no Python code to judge")
    elif options.diff:
        # As bytes: Windows would end the lines with \r\n, and git would refuse the patch.
        sys.stdout.flush()
        sys.stdout.buffer.write(as_diff(result))
        sys.stdout.buffer.flush()
    else:
        print(as_text(result, _style))
        if os.environ.get("GITHUB_ACTIONS") == "true" and result.findings:
            print(as_annotations(result))
    return int(options.fail_over is not None and result.percent > options.fail_over)


def _interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


class _Clock:
    """When to look no further: after some minutes, or at the first Ctrl-C."""

    def __init__(self, minutes: float | None) -> None:
        self.end = time.monotonic() + 60 * minutes if minutes else None
        self.interrupted = False
        self._search: Search | None = None

    def has_time(self) -> bool:
        return not self.interrupted and (self.end is None or time.monotonic() < self.end)

    @contextlib.contextmanager
    def watch(self, search: Search) -> Iterator[None]:
        self._search = search
        timer = None
        if self.end is not None:
            # The rest is for the last check, and to see what the lines do.
            left = max(0.0, self.end - time.monotonic())
            rest = max(0.2 * left, min(0.6 * left, 2 * search.baseline.seconds))
            timer = threading.Timer(left - rest, self._stop)
            timer.daemon = True
            timer.start()
        before = None
        with contextlib.suppress(ValueError):  # not in the main thread
            before = signal.signal(signal.SIGINT, self._on_interrupt)
        try:
            yield
        finally:
            if timer is not None:
                timer.cancel()
            if before is not None:
                signal.signal(signal.SIGINT, before)

    def _stop(self) -> None:
        if self._search is not None:
            self._search.stop_looking()

    def _on_interrupt(self, signum: int, frame: object) -> None:
        if self.interrupted:
            raise KeyboardInterrupt
        self.interrupted = True
        self._stop()
        _progress_end()
        _say("zavorra: stopping, after a last check of what was found (Ctrl-C again: at once)")


def _judge(options: argparse.Namespace, pytest_args: list[str]) -> Result:
    clock = _Clock(options.minutes)
    directory = Path.cwd()
    change = read_change(directory, options.base)
    files = split(change)
    if not any(parts.judged for parts in files):
        return Result(change.description)
    python = options.python or find_python(directory, change.root)
    asked = [f"examples: {not options.no_examples}", *pytest_args]
    state = last.state_of(change, directory, python, asked)
    result = None if options.fresh else last.load(change.root, state)
    if result and not result.complete and not (options.apply or options.diff or options.json):
        result = None  # to ask again is to ask for more
    if result:
        _say("zavorra: nothing changed since the last time: this is what was found then")
        if not options.apply:
            return result
    jobs = max(1, options.jobs)
    runner = Runner(directory, python, pytest_args, jobs, examples=not options.no_examples)
    try:
        if result is None:
            result = _search(change, files, runner, jobs, clock)
            last.store(change.root, state, result)
        elif result.sources:
            runner.baseline((parts.file.path for parts in files), change.test_files)
        if options.apply and result.sources:
            _apply(change.root, result, runner)
    finally:
        runner.close()
    return result


def _search(
    change: Change, files: list[FilePieces], runner: Runner, jobs: int, clock: _Clock
) -> Result:
    judged = sum(len(parts.judged) for parts in files)
    _say(f"zavorra: {judged} lines of code added {change.description}")
    lines = {parts.file.path: parts.judged for parts in files}
    baseline = runner.baseline(lines, change.test_files, lines)
    files = [parts for parts in files if not _holds(parts, baseline.test_files)]
    ignored = [parts for parts in files if not _holds(parts, baseline.loaded)]
    files = [parts for parts in files if parts not in ignored]
    if not files and not ignored:
        return Result(change.description)
    if not files:
        raise ZavorraError(
            "the tests import none of the changed files. If the project is installed, "
            "install it in editable mode (pip install -e .)"
        )
    _say(f"zavorra: {len(baseline.passed)} tests pass in {baseline.seconds:.1f}s")
    if baseline.seconds > SLOW and clock.end is None:
        _say(
            "zavorra: this can take long. Ctrl-C stops it and shows what was found; --minutes "
            "does so by itself. To run only some tests: zavorra -- tests/unit"
        )
    silent = [
        f"{count} {what}"
        for count, what in ((baseline.skipped, "skipped"), (baseline.failed, "failed"))
        if count
    ]
    if silent:
        _say(f"zavorra: {' and '.join(silent)}: the code only those tests need will be listed")
    names = [parts.file.name for parts in ignored if parts.judged]
    if names:
        _say(f"zavorra: not judged, since no test imports them: {_some(names)}")
    alone = [p.file.name for p in ignored if p.judged and is_left_behind(change.root, p.file)]
    if alone:
        _say(f"zavorra: new, and nothing in the project has their name: {_some(alone)}")
    if not any(parts.judged for parts in files):
        return Result(change.description, not_judged=names)
    if runner.blind:
        _say(
            "zavorra: only --apply shows what these tests think, since they read your files or "
            f"start programs that do: {_some(runner.blind)}"
        )
    progress = _Progress(runner)
    search = Search(files, baseline, runner, jobs, progress)
    with clock.watch(search):
        search.run()
        effects = find_effects(search, runner, jobs, clock.has_time)
        effects |= find_unused(change.root, search.accepted)
    _progress_end()
    if search.dropped:
        _say(
            f"zavorra: left out, since they do not pass every time: {_some(sorted(search.dropped))}"
        )
    result = summarize(change, files, search, effects, runner.runs)
    result.not_judged = names
    result.not_seen = runner.blind
    return result


def _holds(parts: FilePieces, paths: Set[str]) -> bool:
    return os.path.realpath(parts.file.path) in paths


def _some(names: list[str]) -> str:
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(names[:5]) + more


def split(change: Change) -> list[FilePieces]:
    elsewhere = moved(change.before, change.after)
    files = []
    errors = []
    for file in change.files:
        try:
            files.append(FilePieces(file, elsewhere))
        except SyntaxError as error:  # a template, for example
            place = f"{file.name}, line {error.lineno}" if error.lineno else file.name
            errors.append(f"{place}: {error.msg}")
    if errors and not files:
        raise ZavorraError(errors[0])
    if errors:
        _say(f"zavorra: not judged, since it is not valid Python: {_some(errors)}")
    return files


def _apply(root: Path, result: Result, runner: Runner) -> None:
    """Write the files, and put them back if the tests do not pass with what is on disk."""
    tests = frozenset(result.passing)
    try:
        last.apply(root, result)
        broken = runner.failing({}, tests)
        if broken:
            broken &= runner.failing({}, tests)
        if broken:
            raise ZavorraError(
                "your files are as they were: with the lines gone from the disk, "
                f"{_some(sorted(broken))} would fail. Does it start a program that reads them?"
            )
    except BaseException:
        with contextlib.suppress(ZavorraError):
            last.undo(root)
        raise
    _say("zavorra: the lines are gone, and the tests pass. To have them back: zavorra --undo")


def _style(kind: str, text: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{_CODES[kind]}m{text}\033[0m"


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


class _Progress:
    """How far it is: always there in a terminal, a line now and then in a log."""

    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.started = self.said = time.monotonic()

    def __call__(self, lines: int) -> None:
        text = f"zavorra: {self.runner.runs} runs, {lines} lines can go"
        now = time.monotonic()
        if sys.stderr.isatty():
            print(f"\r\033[K{text}", end="", file=sys.stderr, flush=True)
        elif now - self.said > QUIET:
            self.said = now
            _say(f"{text} so far, after {now - self.started:.0f}s")


def _progress_end() -> None:
    if sys.stderr.isatty():
        print("\r\033[K", end="", file=sys.stderr, flush=True)
