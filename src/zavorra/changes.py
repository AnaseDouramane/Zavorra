"""Read from git which lines of which files a change adds or replaces."""

from __future__ import annotations

import io
import re
import subprocess
import tokenize
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from zavorra.errors import ZavorraError
from zavorra.languages.grammar import LANGUAGES, language_of

SUFFIXES = (".py", *(suffix for language in LANGUAGES for suffix in language.suffixes))
_LONG = 2000  # letters in a line that nobody wrote by hand
_GENERATED = re.compile(r"@generated|\bDO NOT EDIT\b|\bauto-?generated\b", re.IGNORECASE)
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Hunk:
    """Lines `start`..`end` of the new file (1-based, inclusive) and what they replaced."""

    start: int
    end: int
    old: tuple[str, ...]


@dataclass(eq=False)
class ChangedFile:
    path: Path
    name: str
    lines: list[str]
    encoding: str
    hunks: list[Hunk] = field(default_factory=list)
    old_source: str | None = None

    @property
    def source(self) -> str:
        return "\n".join(self.lines)

    @property
    def added(self) -> frozenset[int]:
        return frozenset(n for hunk in self.hunks for n in range(hunk.start, hunk.end + 1))


@dataclass
class Change:
    root: Path
    base: str
    description: str
    files: list[ChangedFile]
    test_files: list[Path] = field(default_factory=list)
    # Everything in the changed files, as it was and as it is, by their names.
    before: dict[str, str] = field(default_factory=dict)
    after: dict[str, str] = field(default_factory=dict)


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args], cwd=root, capture_output=True, check=False
    )
    if done.returncode:
        raise ZavorraError(done.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return done.stdout.decode(errors="replace")


def _succeeds(root: Path, *args: str) -> str | None:
    try:
        return git(root, *args).strip()
    except ZavorraError:
        return None


def is_test_file(name: str) -> bool:
    if (language := language_of(name)) is not None:
        return language.is_test_file(name)
    path = PurePosixPath(name)
    if path.name == "conftest.py" or re.fullmatch(r"(test_.*|.*_test|tests)\.py", path.name):
        return True
    return any(part in {"test", "tests", "testing"} for part in path.parts[:-1])


_PACKAGES = re.compile(r"(^|/)(node_modules|bower_components|vendor|\.?gems|\.bundle)/")


def _in_environment(root: Path, name: str) -> bool:
    """Whether a file came with a package, and git was not told to ignore it."""
    return _PACKAGES.search(name) is not None or any(
        (root / folder / "pyvenv.cfg").exists() for folder in PurePosixPath(name).parents
    )


def _choose_base(root: Path, base: str | None, patterns: list[str]) -> tuple[str, str]:
    if base is not None:
        merge_base = _succeeds(root, "merge-base", base, "HEAD")
        if merge_base is None:
            raise ZavorraError(
                f"git does not know '{base}', or it shares no history with HEAD{_shallow(root)}"
            )
        return merge_base, f"since {base}"
    head = _succeeds(root, "rev-parse", "HEAD")
    if head is None:
        raise ZavorraError("this repository has no commit to compare with yet")
    if git(root, "status", "--porcelain", "--", *patterns).strip():
        return head, "in uncommitted changes"
    for branch in ("origin/HEAD", "main", "master"):
        merge_base = _succeeds(root, "merge-base", branch, "HEAD")
        if merge_base and merge_base != head:
            return merge_base, f"since {branch}"
    parent = _succeeds(root, "rev-parse", "HEAD^")
    if parent is None:
        raise ZavorraError(
            f"nothing to compare: no uncommitted change and a single commit{_shallow(root)}"
        )
    return parent, "in the last commit"


def _shallow(root: Path) -> str:
    if _succeeds(root, "rev-parse", "--is-shallow-repository") != "true":
        return ""
    return ". This clone is shallow: get the history first (fetch-depth: 0 in GitHub Actions)"


def decode(data: bytes, name: str = "x.py") -> tuple[str, str]:
    if not name.endswith(".py"):
        try:
            return data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            return data.decode("latin-1"), "latin-1"
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    return data.decode(encoding), encoding


def read_root(directory: Path) -> Path:
    top = _succeeds(directory, "rev-parse", "--show-toplevel")
    if top is None:
        raise ZavorraError("not a git repository: Zavorra needs git to know what changed")
    return Path(top)


def _is_generated(source: str) -> bool:
    """Whether a tool wrote it, so that nobody would take lines out of it by hand."""
    return (
        _GENERATED.search("\n".join(source.split("\n", 10)[:10])) is not None
        or max(map(len, source.split("\n"))) > _LONG
    )


def read_change(
    directory: Path, base: str | None = None, suffixes: Iterable[str] = SUFFIXES
) -> Change:
    root = read_root(directory)
    patterns = [f"*{suffix}" for suffix in suffixes]
    commit, description = _choose_base(root, base, patterns)

    hunks: dict[str, list[Hunk]] = {}
    old_names: dict[str, str | None] = {}
    diff = git(
        root, "diff", "-U0", "--inter-hunk-context=0", "-M", "--no-color", "--no-ext-diff",
        "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=AMR", commit, "--", *patterns,
    )  # fmt: skip
    current: list[Hunk] = []
    old_name: str | None = None
    pending: tuple[int, int] | None = None
    old_lines: list[str] = []
    left_old = left_new = 0

    def close() -> None:
        nonlocal pending
        if pending is not None:
            current.append(Hunk(*pending, tuple(old_lines)))
            pending = None

    for line in diff.split("\n"):
        if left_old or left_new:  # inside a hunk, whatever the line looks like
            if line.startswith("-"):
                old_lines.append(line[1:])
                left_old -= 1
            elif line.startswith("+"):
                left_new -= 1
            continue
        if match := _HUNK.match(line):
            close()
            left_old = int(match[2] or 1)
            left_new = int(match[4] or 1)
            start = int(match[3])
            old_lines = []
            # A pure deletion adds nothing that could be judged.
            pending = (start, start + left_new - 1) if left_new else None
        elif line.startswith("diff --git "):
            close()
            old_name = None
        elif line.startswith("--- "):
            old_name = None if line == "--- /dev/null" else line[6:].rstrip("\t")
        elif line.startswith("+++ "):
            name = line[6:].rstrip("\t")
            current = hunks.setdefault(name, [])
            old_names[name] = old_name
    close()

    new = git(root, "ls-files", "-z", "-o", "--exclude-standard", "--", *patterns)
    for name in new.split("\0"):
        if name and not _in_environment(root, name):
            hunks[name] = []
            old_names[name] = None

    files = []
    for name in sorted(hunks):
        path = root / name
        if is_test_file(name) or not path.is_file():
            continue
        try:
            source, encoding = decode(path.read_bytes(), name)
        except (SyntaxError, UnicodeDecodeError):
            continue
        if language_of(name) is not None and _is_generated(source):
            continue
        lines = source.split("\n")
        old = old_names[name]
        file = ChangedFile(path, name, lines, encoding, hunks[name])
        if old is None:
            file.hunks = [Hunk(1, len(lines), ())]
        else:
            file.old_source = git(root, "show", f"{commit}:{old}")
        if file.hunks:
            files.append(file)
    test_files = [root / name for name in hunks if is_test_file(name)]
    old = git(
        root, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=DM", commit, "--",
        *patterns,
    )  # fmt: skip
    changed = {name for name in old.split("\0") if name}
    before = {name: git(root, "show", f"{commit}:{name}") for name in sorted(changed)}
    after = {
        name: (root / name).read_bytes().decode(errors="replace")
        for name in sorted(changed | set(hunks))
        if (root / name).is_file()
    }
    return Change(root, commit, description, files, test_files, before, after)
