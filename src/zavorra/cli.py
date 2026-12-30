"""The command line."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import signal
import sys
from collections.abc import Callable, Sequence, Set
from pathlib import Path

from zavorra import __version__
from zavorra.changes import Change, read_change
from zavorra.errors import ZavorraError
from zavorra.meaning import moved
from zavorra.pieces import FilePieces
from zavorra.report import Result, as_diff, as_json, as_text, summarize
from zavorra.runner import Runner, find_python
from zavorra.search import Search

SLOW = 60.0  # seconds for all the tests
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
    parser.add_argument("--apply", action="store_true", help="take the lines out of your files")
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
    return int(options.fail_over is not None and result.percent > options.fail_over)


def _interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def _judge(options: argparse.Namespace, pytest_args: list[str]) -> Result:
    directory = Path.cwd()
    change = read_change(directory, options.base)
    files = split(change)
    nothing = Result(change.description)
    if not any(parts.judged for parts in files):
        return nothing
    runner = Runner(directory, options.python or find_python(directory, change.root), pytest_args)
    try:
        judged = sum(len(parts.judged) for parts in files)
        _say(f"zavorra: {judged} lines of code added {change.description}")
        baseline = runner.baseline((parts.file.path for parts in files), change.test_files)
        files = [parts for parts in files if not _holds(parts, baseline.test_files)]
        ignored = [parts for parts in files if not _holds(parts, baseline.loaded)]
        files = [parts for parts in files if parts not in ignored]
        if not files and not ignored:
            return nothing
        if not files:
            raise ZavorraError(
                "the tests import none of the changed files. If the project is installed, "
                "install it in editable mode (pip install -e .)"
            )
        _say(f"zavorra: {len(baseline.passed)} tests pass in {baseline.seconds:.1f}s")
        if baseline.seconds > SLOW:
            _say("zavorra: this can take long. To run only some tests: zavorra -- tests/unit")
        silent = [
            f"{count} {what}"
            for count, what in ((baseline.skipped, "skipped"), (baseline.failed, "failed"))
            if count
        ]
        if silent:
            _say(f"zavorra: {' and '.join(silent)}: the code only those tests need will be listed")
        if names := [parts.file.name for parts in ignored if parts.judged]:
            _say(f"zavorra: not judged, since no test imports them: {_some(names)}")
        if not any(parts.judged for parts in files):
            nothing.not_judged = names
            return nothing
        search = Search(
            files, baseline, runner, max(1, options.jobs), lambda n: _progress(runner.runs, n)
        )
        search.run()
        _progress_end()
        if search.dropped:
            _say(
                f"zavorra: left out, since they do not pass every time: "
                f"{_some(sorted(search.dropped))}"
            )
        result = summarize(change, files, search, len(search.tests), runner.runs)
        result.not_judged = names
        result.left_out = sorted(search.dropped)
        if options.apply and result.sources:
            _apply(files, result, lambda: runner.failing({}, search.tests))
    finally:
        runner.close()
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


def _apply(files: list[FilePieces], result: Result, failing: Callable[[], frozenset[str]]) -> None:
    """Write the files, and put them back if the tests do not pass with what is on disk."""
    written: list[tuple[Path, bytes, bytes]] = []
    for parts in files:
        if parts.file.name in result.sources:
            before, after = (s.encode(parts.file.encoding) for s in result.sources[parts.file.name])
            if parts.file.path.read_bytes() != before:
                raise ZavorraError(f"{parts.file.name} changed in the meantime; nothing written")
            written.append((parts.file.path, before, after))
    try:
        for path, _, after in written:
            path.write_bytes(after)
        broken = failing()
        if broken:
            broken &= failing()
        if broken:
            raise ZavorraError(
                "your files are as they were: with the lines gone from the disk, "
                f"{_some(sorted(broken))} would fail. Does it start a program that reads them?"
            )
    except BaseException:
        for path, before, _ in written:
            path.write_bytes(before)
        raise


def _style(kind: str, text: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{_CODES[kind]}m{text}\033[0m"


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _progress(runs: int, lines: int) -> None:
    if sys.stderr.isatty():
        print(f"\r\033[Kzavorra: {runs} runs, {lines} lines can go", end="", file=sys.stderr)


def _progress_end() -> None:
    if sys.stderr.isatty():
        print("\r\033[K", end="", file=sys.stderr, flush=True)
