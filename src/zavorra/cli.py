"""The command line."""

from __future__ import annotations

import argparse
import io
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from zavorra import __version__
from zavorra.changes import Change, read_change
from zavorra.errors import ZavorraError
from zavorra.meaning import moved
from zavorra.pieces import FilePieces
from zavorra.report import Result, as_diff, as_json, as_text, summarize
from zavorra.runner import Runner, find_python
from zavorra.search import Search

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
    try:
        result = _judge(options, pytest_args)
    except ZavorraError as error:
        print(f"zavorra: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if result is None:
        print("zavorra: this change adds no Python code to judge", file=sys.stderr)
        return 0
    if options.json:
        print(as_json(result))
    elif options.diff:
        # As bytes: Windows would end the lines with \r\n, and git would refuse the patch.
        sys.stdout.flush()
        sys.stdout.buffer.write(as_diff(result).encode())
        sys.stdout.buffer.flush()
    else:
        print(as_text(result, _style))
    return int(options.fail_over is not None and result.percent > options.fail_over)


def _judge(options: argparse.Namespace, pytest_args: list[str]) -> Result | None:
    directory = Path.cwd()
    change = read_change(directory, options.base)
    files = split(change)
    if not any(parts.judged for parts in files):
        return None
    runner = Runner(directory, options.python or find_python(directory, change.root), pytest_args)
    try:
        judged = sum(len(parts.judged) for parts in files)
        _say(f"zavorra: {judged} lines of code added {change.description}")
        baseline = runner.baseline((parts.file.path for parts in files), change.test_files)
        if not baseline.loaded:
            raise ZavorraError(
                "the tests import none of the changed files. If the project is installed, "
                "install it in editable mode (pip install -e .)"
            )
        _say(f"zavorra: {len(baseline.passed)} tests pass in {baseline.seconds:.1f}s")
        silent = [
            f"{count} {what}"
            for count, what in ((baseline.skipped, "skipped"), (baseline.failed, "failed"))
            if count
        ]
        if silent:
            _say(f"zavorra: {' and '.join(silent)}: the code only those tests need will be listed")
        search = Search(
            files, baseline, runner, max(1, options.jobs), lambda n: _progress(runner.runs, n)
        )
        search.run()
        _progress_end()
        result = summarize(change, files, search, len(baseline.passed), runner.runs)
    finally:
        runner.close()
    if options.apply:
        _apply(files, result)
    return result


def split(change: Change) -> list[FilePieces]:
    elsewhere = moved(change.before, change.after)
    files = []
    for file in change.files:
        try:
            files.append(FilePieces(file, elsewhere))
        except SyntaxError as error:
            raise ZavorraError(f"{file.name}, line {error.lineno}: {error.msg}") from None
    return files


def _apply(files: list[FilePieces], result: Result) -> None:
    for parts in files:
        if parts.file.name in result.sources:
            before, after = result.sources[parts.file.name]
            path = parts.file.path
            if path.read_bytes() != before.encode(parts.file.encoding):
                raise ZavorraError(f"{parts.file.name} changed in the meantime; nothing written")
            path.write_bytes(after.encode(parts.file.encoding))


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
