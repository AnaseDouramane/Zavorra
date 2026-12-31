"""Read from git which lines of which Python files a change adds or replaces."""

from __future__ import annotations

import io
import re
import subprocess
import tokenize
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from zavorra.errors import ZavorraError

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
    # Everything in the changed files, as it was and as it is.
    before: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)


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
    path = PurePosixPath(name)
    if path.name == "conftest.py" or re.fullmatch(r"(test_.*|.*_test|tests)\.py", path.name):
        return True
    return any(part in {"test", "tests", "testing"} for part in path.parts[:-1])


def _in_environment(root: Path, name: str) -> bool:
    """Whether a file is in a virtual environment that git was not told to ignore."""
    return any((root / folder / "pyvenv.cfg").exists() for folder in PurePosixPath(name).parents)


def _choose_base(root: Path, base: str | None) -> tuple[str, str]:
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
    if git(root, "status", "--porcelain", "--", "*.py").strip():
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


def decode(data: bytes) -> tuple[str, str]:
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    return data.decode(encoding), encoding


def read_root(directory: Path) -> Path:
    top = _succeeds(directory, "rev-parse", "--show-toplevel")
    if top is None:
        raise ZavorraError("not a git repository: Zavorra needs git to know what changed")
    return Path(top)


def read_change(directory: Path, base: str | None = None) -> Change:
    root = read_root(directory)
    commit, description = _choose_base(root, base)

    hunks: dict[str, list[Hunk]] = {}
    old_names: dict[str, str | None] = {}
    diff = git(
        root, "diff", "-U0", "--inter-hunk-context=0", "-M", "--no-color", "--no-ext-diff",
        "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=AMR", commit, "--", "*.py",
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

    for name in git(root, "ls-files", "-z", "-o", "--exclude-standard", "--", "*.py").split("\0"):
        if name and not _in_environment(root, name):
            hunks[name] = []
            old_names[name] = None

    files = []
    for name in sorted(hunks):
        path = root / name
        if is_test_file(name) or not path.is_file():
            continue
        try:
            source, encoding = decode(path.read_bytes())
        except (SyntaxError, UnicodeDecodeError):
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
        root, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=DM", commit, "--", "*.py"
    )
    changed = {name for name in old.split("\0") if name}
    before = [git(root, "show", f"{commit}:{name}") for name in sorted(changed)]
    after = [
        (root / name).read_bytes().decode(errors="replace")
        for name in sorted(changed | set(hunks))
        if (root / name).is_file()
    ]
    return Change(root, commit, description, files, test_files, before, after)
