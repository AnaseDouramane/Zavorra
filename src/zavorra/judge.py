"""The languages of a change, each with its own way to run the tests."""

from __future__ import annotations

import shlex
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence, Set
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from zavorra.changes import Change, ChangedFile
from zavorra.effects import NEVER, UNKNOWN, Effect, find_effects, find_unused
from zavorra.errors import ZavorraError
from zavorra.languages.grammar import LANGUAGES, Language, language_of
from zavorra.meaning import moved
from zavorra.mentions import Mentions
from zavorra.pieces import FilePieces, Piece, Pieces
from zavorra.printable import in_line
from zavorra.runner import Baseline, Runner, find_python
from zavorra.search import Search, Tests

if TYPE_CHECKING:
    from zavorra.languages.suite import Suite
    from zavorra.languages.toolchain import Toolchain

Say = Callable[[str], None]
PYTHON = "Python"
_TOGETHER = {"TypeScript": "JavaScript", "C++": "C"}  # the same tests judge both
_NAMES = {"C#": "csharp", "C++": "cpp"}  # as they are written in a command


class Judge(Protocol):
    """All the changed files that the same tests can judge."""

    name: str
    files: list[Any]

    def start(self) -> Tests:
        """The runner, once there is something to run."""
        ...

    def baseline(self, change: Change, look: bool = True) -> Baseline: ...

    def is_broken(self) -> Callable[[dict[Path, str]], bool]: ...

    def effects(
        self, change: Change, search: Search, has_time: Callable[[], bool]
    ) -> dict[Piece, Effect]: ...

    def fails_on_disk(self, tests: frozenset[str]) -> frozenset[str]:
        """Those of `tests` that do not pass with your files as they are now."""
        ...

    def build_first(self) -> list[str]:
        """Have the code built before the tests, from now on, and say how. Nothing: no way to."""
        ...

    def close(self) -> None: ...


class PythonJudge:
    name = PYTHON

    def __init__(
        self, files: list[Any], directory: Path, root: Path, python: str | None,
        args: Sequence[str], jobs: int, examples: bool,
    ) -> None:  # fmt: skip
        self.files = files
        self.python = python or find_python(directory, root)
        self._directory = directory
        self._root = root
        self._args = args
        self._jobs = jobs
        self._examples = examples
        self._runner: Runner | None = None

    def start(self) -> Runner:
        if self._runner is None:
            self._runner = Runner(
                self._directory, self.python, self._args, self._jobs, examples=self._examples
            )
        return self._runner

    def baseline(self, change: Change, look: bool = True) -> Baseline:
        lines = {parts.file.path: parts.judged for parts in self.files}
        return self.start().baseline(lines, change.test_files, lines if look else None)

    def is_broken(self) -> Callable[[dict[Path, str]], bool]:
        return Mentions(self._root, [parts.file for parts in self.files]).broken

    def effects(
        self, change: Change, search: Search, has_time: Callable[[], bool]
    ) -> dict[Piece, Effect]:
        effects = find_effects(search, self.start(), self._jobs, has_time)
        return effects | find_unused(change.root, search.accepted)

    def fails_on_disk(self, tests: frozenset[str]) -> frozenset[str]:
        return self.start().failing({}, tests)

    def build_first(self) -> list[str]:
        return []

    def close(self) -> None:
        if self._runner is not None:
            self._runner.close()


class CodeJudge:
    """Any other language: the test tool of the project runs in copies of it."""

    def __init__(
        self, name: str, files: list[Any], tools: Callable[[], list[Toolchain]], root: Path,
        jobs: int, say: Say,
    ) -> None:  # fmt: skip
        self.name = name
        self.files = files
        self._tools = tools
        self._root = root
        self._jobs = jobs
        self._say = say
        self._suite: Suite | None = None

    def start(self) -> Suite:
        if self._suite is None:
            from zavorra.languages.suite import Suite

            self._suite = Suite(self._root, self._tools(), self.files, self._jobs, self._say)
        return self._suite

    def baseline(self, change: Change, look: bool = True) -> Baseline:
        return self.start().baseline(look)

    def is_broken(self) -> Callable[[dict[Path, str]], bool]:
        mentions = Mentions(self._root, [parts.file for parts in self.files])
        if self.name not in {"JavaScript", ""}:
            return mentions.broken
        from zavorra.languages.web import Links

        links = Links(self._root, self.files)
        return lambda sources: links.broken(sources) or mentions.broken(sources)

    def effects(
        self, change: Change, search: Search, has_time: Callable[[], bool]
    ) -> dict[Piece, Effect]:
        effects = {
            piece: Effect(NEVER if search.never_ran(piece) else UNKNOWN)
            for piece in search.accepted
        }
        inside = [piece for piece in search.accepted if not piece.outside]
        suffixes = {suffix for language in _family(self.name) for suffix in language.suffixes}
        if self.name == "JavaScript":
            suffixes |= {".vue", ".svelte", ".astro", ".html"}
        patterns = [f"*{suffix}" for suffix in sorted(suffixes)]
        return effects | find_unused(change.root, inside, patterns)

    def fails_on_disk(self, tests: frozenset[str]) -> frozenset[str]:
        files = [parts.file for parts in self.files]
        now = {f.path: f.path.read_bytes().decode(f.encoding, "surrogateescape") for f in files}
        return self.start().failing(now, tests)

    def build_first(self) -> list[str]:
        if self._suite is None or self._suite.stopped or self.name != "JavaScript":
            return []
        from zavorra.languages.javascript import build_first

        tools = self._suite.tools
        if found := build_first(tools):
            self.close()
            self._suite, self._tools = None, lambda: tools
        return found

    def close(self) -> None:
        if self._suite is not None:
            self._suite.close()


def judges(
    change: Change, directory: Path, *, python: str | None, args: Sequence[str], jobs: int,
    examples: bool, only: Sequence[str], command: str | None, say: Say,
) -> list[Judge]:  # fmt: skip
    """One for each group of files that have the same tests, the largest first."""
    groups: dict[str, list[ChangedFile]] = defaultdict(list)
    wanted = {_plain(name) for name in only}
    for file in change.files:
        language = language_of(file.name)
        name = language.name if language else PYTHON
        if not wanted or _plain(name) in wanted:
            groups["" if command else _TOGETHER.get(name, name)].append(file)
    found: list[Judge] = []
    parts: list[Any]
    for name, files in groups.items():
        if name == PYTHON:
            parts = split(change, say)
            if any(each.judged for each in parts):
                found.append(
                    PythonJudge(parts, directory, change.root, python, args, jobs, examples)
                )
            continue
        parts = [*_split_code(change, files, say)]
        if not name and any(language_of(file.name) is None for file in files):
            parts += split(change, say)
        if any(each.judged for each in parts):
            tools = _tools(name, parts, directory, change.root, args, command)
            found.append(CodeJudge(name, parts, tools, change.root, jobs, say))
    if args and len(found) > 1:
        names = " or ".join(f"--only {_plain(judge.name)}" for judge in found)
        raise ZavorraError(f"the arguments after -- are for one test tool: say which with {names}")
    return sorted(found, key=lambda judge: -sum(len(each.judged) for each in judge.files))


def languages() -> list[str]:
    """What `--only` takes."""
    return [_plain(PYTHON), *(_plain(language.name) for language in LANGUAGES)]


def _plain(name: str) -> str:
    return _NAMES.get(name, name).lower()


def _family(name: str) -> list[Language]:
    return [
        language
        for language in LANGUAGES
        if not name or name in (language.name, _TOGETHER.get(language.name))
    ]


def split(change: Change, say: Say = lambda text: None) -> list[FilePieces]:
    """The Python files of a change, in pieces."""
    before, after = (
        [source for name, source in sources.items() if name.endswith(".py")]
        for sources in (change.before, change.after)
    )
    elsewhere = moved(before, after)
    files, errors, deep = [], [], list[str]()
    for file in change.files:
        if language_of(file.name) is not None:
            continue
        try:
            files.append(FilePieces(file, elsewhere))
        except SyntaxError as error:  # a template, for example
            place = f"{file.name}, line {error.lineno}" if error.lineno else file.name
            errors.append(f"{place}: {error.msg}")
        except (RecursionError, MemoryError):
            deep.append(file.name)
    _say_deep(deep, say)
    if errors and len(errors) == len(change.files):
        raise ZavorraError(errors[0])
    if errors:
        say(f"zavorra: not judged, since it is not valid Python: {some(errors)}")
    return files


def _say_deep(names: list[str], say: Say) -> None:
    if names:
        say(f"zavorra: not judged, since it is nested too deeply: {some(names)}")


def _split_code(change: Change, files: Iterable[ChangedFile], say: Say) -> list[Pieces]:
    """The files in other languages, in pieces."""
    groups: dict[str, list[ChangedFile]] = defaultdict(list)
    for file in files:
        if (language := language_of(file.name)) is not None:
            groups[language.name].append(file)
    if not groups:
        return []
    if find_spec("tree_sitter") is None:
        raise ZavorraError("to judge code that is not Python, install tree-sitter as well")
    from zavorra.languages.code import CodePieces, moved_code, protected
    from zavorra.languages.scripts import ScriptPieces
    from zavorra.languages.web import WebPieces

    kinds: dict[str, type[CodePieces]] = {
        "JavaScript": WebPieces, "TypeScript": WebPieces, "PHP": ScriptPieces, "Ruby": ScriptPieces,
    }  # fmt: skip
    found: list[Pieces] = []
    deep: list[str] = []
    for name, some_files in groups.items():
        language = next(each for each in LANGUAGES if each.name == name)
        before, after = (
            {path: source for path, source in sources.items() if language_of(path) is language}
            for sources in (change.before, change.after)
        )
        elsewhere = moved_code(before, after, language)
        needed = protected(change.root, language)
        kind = kinds.get(name, CodePieces)
        for file in some_files:
            try:
                found.append(kind(file, language, elsewhere, needed))
            except RecursionError:
                deep.append(file.name)
    _say_deep(deep, say)
    return found


def _tools(
    name: str, parts: list[Any], directory: Path, root: Path, args: Sequence[str],
    command: str | None,
) -> Callable[[], list[Toolchain]]:  # fmt: skip
    """Look for the test tools when they are needed: it can take a moment."""
    paths = [each.file.path for each in parts if each.judged]

    def find() -> list[Toolchain]:
        from zavorra.languages import tools

        if command:
            return [tools.command(root, directory, " ".join([command, shlex.join(args)]).strip())]
        found = tools.find(name, root, paths, args)
        if not found:
            raise ZavorraError(
                f"no test tool that Zavorra knows for {name}: say how to run the tests "
                "with --test, for example --test 'make check'"
            )
        return found

    return find


def holds(parts: Pieces, paths: Set[str]) -> bool:
    return parts.file.real in paths


def some(names: Sequence[str]) -> str:
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(map(in_line, names[:5])) + more
