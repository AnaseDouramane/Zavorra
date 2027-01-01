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
from collections.abc import Iterator, Sequence
from pathlib import Path

from zavorra import __version__, last
from zavorra.changes import Change, read_change, read_root
from zavorra.effects import is_left_behind
from zavorra.errors import ZavorraError
from zavorra.judge import PYTHON, Judge, PythonJudge, holds, judges, languages, some
from zavorra.pieces import Pieces
from zavorra.printable import printable
from zavorra.report import Result, as_annotations, as_diff, as_json, as_text, summarize
from zavorra.search import Search, Tests

SLOW = 60.0  # seconds for all the tests
QUIET = 30.0  # seconds without a word, in a log
DEEP = 20_000  # calls within calls: expressions with thousands of terms are as deep
_CODES = {"bold": "1", "dim": "2"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zavorra",
        description="Find the lines you added that no test needs.",
        epilog="Arguments after -- go to the test tool: zavorra -- tests/unit -m 'not slow'",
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
    parser.add_argument(
        "--test",
        metavar="COMMAND",
        help="how to run the tests, if not found: any command that fails when one does",
    )
    parser.add_argument(
        "--only",
        action="append",
        choices=languages(),
        metavar="LANGUAGE",
        help=f"judge no other language ({', '.join(languages())})",
    )
    parser.add_argument("--python", help="interpreter to run the Python tests with")
    parser.add_argument("--version", action="version", version=f"zavorra {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    tool_args: list[str] = []
    if "--" in args:
        split = args.index("--")
        args, tool_args = args[:split], args[split + 1 :]
    options = _parser().parse_args(args)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")  # code the terminal has no letters for
    sys.setrecursionlimit(max(DEEP, sys.getrecursionlimit()))
    with contextlib.suppress(ValueError):  # not in the main thread
        signal.signal(signal.SIGTERM, _interrupt)
        # The terminal was closed. With `nohup` that is no reason to stop.
        if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
            signal.signal(signal.SIGHUP, _interrupt)
    try:
        if options.undo:
            names = last.undo(read_root(Path.cwd()))
            _say(f"zavorra: as before: {some(names)}")
            return 0
        result = _judge(options, tool_args)
    except ZavorraError as error:
        _say(f"zavorra: {error}")
        return 2
    except KeyboardInterrupt:
        return 130
    if options.json:  # also with nothing judged: who reads it expects JSON
        print(as_json(result))
    elif not result.judged:
        _say("zavorra: this change adds no code to judge")
    elif options.diff:
        # As bytes: Windows would end the lines with \r\n, and git would refuse the patch.
        sys.stdout.flush()
        sys.stdout.buffer.write(as_diff(result))
        sys.stdout.buffer.flush()
    else:
        text = as_text(result, _style)
        if os.environ.get("GITHUB_ACTIONS") != "true":
            print(text)
        else:
            print(text.replace("##[", "## ["))  # or its log takes this for a command
            if result.findings:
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
    def watch(self, search: Search, share: float = 1.0) -> Iterator[None]:
        self._search = search
        timer = None
        if self.end is not None:
            # The rest is for the last check, and to see what the lines do.
            left = share * max(0.0, self.end - time.monotonic())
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


def _judge(options: argparse.Namespace, args: list[str]) -> Result:
    clock = _Clock(options.minutes)
    directory = Path.cwd()
    change = read_change(directory, options.base)
    if change.generated:
        _say(f"zavorra: not judged, since a program writes them: {some(change.generated)}")
    judging = judges(
        change, directory, python=options.python, args=args, jobs=max(1, options.jobs),
        examples=not options.no_examples, only=options.only or [], command=options.test, say=_say,
    )  # fmt: skip
    if not judging:
        return Result(change.description)
    asked = [f"examples: {not options.no_examples}", f"{options.only} {options.test}", *args]
    asked += [judge.python for judge in judging if isinstance(judge, PythonJudge)]
    state = last.state_of(change, directory, asked)
    result = None if options.fresh else last.load(change.root, state)
    if result and not result.complete and not (options.apply or options.diff or options.json):
        result = None  # to ask again is to ask for more
    if result:
        _say("zavorra: nothing changed since the last time: this is what was found then")
        if not options.apply:
            return result
    try:
        if result is None:
            result = _search_all(change, judging, clock, max(1, options.jobs), keep=options.apply)
            last.store(change.root, state, result)
        elif result.sources:
            for judge in judging:
                if judge.name in result.passing:
                    judge.baseline(change, look=False)
        if options.apply and result.sources:
            _apply(change.root, result, judging)
    finally:
        for judge in judging:
            judge.close()
    return result


def _search_all(
    change: Change, judging: list[Judge], clock: _Clock, jobs: int, keep: bool
) -> Result:
    """`keep`: the judges have more to do after this."""
    left = sum(len(parts.judged) for judge in judging for parts in judge.files)
    _say(f"zavorra: {left} lines of code added {change.description}")
    result = Result(change.description)
    for judge in judging:
        mine = sum(len(parts.judged) for parts in judge.files)
        if len(judging) > 1 and judge.name:
            _say(f"zavorra: {judge.name}")
        try:
            result.add(judge.name, _search(change, judge, clock, mine / left, jobs))
        except ZavorraError as error:
            if len(judging) == 1:
                raise
            _say(f"zavorra: not judged: {error}")
            result.not_judged += [parts.file.name for parts in judge.files if parts.judged]
        finally:
            if judge is not judging[-1] and not keep:
                judge.close()
        left -= mine
    return result


def _search(change: Change, judge: Judge, clock: _Clock, share: float, jobs: int) -> Result:
    runner = judge.start()
    try:
        baseline = judge.baseline(change)
    except ZavorraError as error:
        if how := judge.build_first():
            _say(f"zavorra: {str(error).partition('\n')[0]}: once more after {' and '.join(how)}")
            return _search(change, judge, clock, share, jobs)
        raise
    files: list[Pieces] = [p for p in judge.files if not holds(p, baseline.test_files)]
    ignored = [parts for parts in files if not holds(parts, baseline.loaded)]
    files = [parts for parts in files if parts not in ignored]
    if not files and not ignored:
        return Result(change.description)
    if not files and (how := judge.build_first()):
        what = some(_names(ignored))
        _say(f"zavorra: no test runs {what} as it is: once more after {' and '.join(how)}")
        return _search(change, judge, clock, share, jobs)
    if not files:
        raise ZavorraError(
            "the tests import none of the changed files. If the project is installed, "
            "install it in editable mode (pip install -e .)"
            if judge.name == PYTHON
            else f"no test runs anything in the changed files: {some(_names(ignored))}"
        )
    checks = ", ".join(["", *sorted(name for name in runner.also if " > " not in name)])
    count = len(baseline.passed - runner.also)
    passing = f"{count} tests pass" if count != 1 else "1 test passes"
    _say(f"zavorra: {passing} in {baseline.seconds:.1f}s{checks}")
    if baseline.seconds > SLOW and clock.end is None:
        few = " To run only some tests: zavorra -- tests/unit" if judge.name == PYTHON else ""
        _say(
            "zavorra: this can take long. Ctrl-C stops it and shows what was found; --minutes "
            f"does so by itself.{few}"
        )
    silent = [
        f"{count} {what}"
        for count, what in ((baseline.skipped, "skipped"), (baseline.failed, "failed"))
        if count
    ]
    if silent:
        _say(f"zavorra: {' and '.join(silent)}: the code only those tests need will be listed")
    names = _names(ignored)
    if names:
        why = "no test imports them" if judge.name == PYTHON else "no test runs any of them"
        _say(f"zavorra: not judged, since {why}: {some(names)}")
    alone = [p.file.name for p in ignored if p.judged and is_left_behind(change.root, p.file)]
    if alone:
        _say(f"zavorra: new, and nothing in the project has their name: {some(alone)}")
    if not any(parts.judged for parts in files):
        return Result(change.description, not_judged=names)
    if runner.blind:
        _say(
            "zavorra: only --apply shows what these tests think, since they read your files or "
            f"start programs that do: {some(runner.blind)}"
        )
    progress = _Progress(runner)
    search = Search(files, baseline, runner, jobs, progress, judge.is_broken())
    with clock.watch(search, share):
        search.run()
        effects = judge.effects(change, search, clock.has_time)
    _progress_end()
    if search.dropped:
        _say(
            f"zavorra: left out, since they do not pass every time: {some(sorted(search.dropped))}"
        )
    result = summarize(change, files, search, effects, runner.runs)
    result.not_judged = names
    result.failing = baseline.failed
    result.not_seen = runner.blind
    return result


def _names(files: list[Pieces]) -> list[str]:
    return [parts.file.name for parts in files if parts.judged]


def _apply(root: Path, result: Result, judging: list[Judge]) -> None:
    """Write the files, and put them back if the tests do not pass with what is on disk."""
    try:
        last.apply(root, result)
        for judge in judging:
            if not (tests := frozenset(result.passing.get(judge.name, ()))):
                continue
            broken = tests
            for _ in range(3):
                broken = broken and broken & judge.fails_on_disk(tests)
            if broken:  # or do they fail now and then, whatever is there?
                last.undo(root)
                for _ in range(2):
                    broken = broken and broken - judge.fails_on_disk(tests)
                last.apply(root, result)
            if broken:
                raise ZavorraError(
                    "your files are as they were: with the lines gone from the disk, "
                    f"{some(sorted(broken))} would fail. Does it start a program that reads them?"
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
    print(printable(text), file=sys.stderr, flush=True)


class _Progress:
    """How far it is: always there in a terminal, a line now and then in a log."""

    def __init__(self, runner: Tests) -> None:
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
