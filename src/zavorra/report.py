"""Say what can go, and why."""

from __future__ import annotations

import difflib
import json
from collections.abc import Callable
from dataclasses import dataclass, field

from zavorra.changes import Change
from zavorra.pieces import FilePieces, Piece
from zavorra.search import Search

NEVER_RUNS = "no test runs it"
UNNOTICED = "tests run it, none fails without it"
UNUSED = "no test fails without it"
REASONS = {
    "if": "tests pass without the condition",
    "try": "tests pass without the try",
}


@dataclass(frozen=True)
class Finding:
    file: str
    start: int
    end: int
    lines: int
    code: str
    kind: str
    reason: str


@dataclass
class Result:
    description: str
    judged: int = 0
    unneeded: int = 0
    tests: int = 0
    runs: int = 0
    findings: list[Finding] = field(default_factory=list)
    sources: dict[str, tuple[str, str]] = field(default_factory=dict)  # file -> before, after
    encodings: dict[str, str] = field(default_factory=dict)
    not_judged: list[str] = field(default_factory=list)  # files that no test imports
    left_out: list[str] = field(default_factory=list)  # tests that do not pass every time

    @property
    def percent(self) -> float:
        return 100 * self.unneeded / self.judged if self.judged else 0.0


def summarize(
    change: Change, files: list[FilePieces], search: Search, tests: int, runs: int
) -> Result:
    findings: list[Finding] = []
    sources: dict[str, tuple[str, str]] = {}
    unneeded = 0
    for parts in files:
        mine = [p for p in search.accepted if p.file is parts.file]
        if not mine:
            continue
        rendered = parts.render(mine)
        assert rendered is not None
        sources[parts.file.name] = (parts.file.source, rendered)
        seen: set[int] = set()
        for piece in sorted(mine, key=lambda p: (p.start, -p.end, p.kind != "delete")):
            lines = (piece.deleted & parts.judged) - seen
            seen |= lines
            if lines:
                findings.append(_finding(piece, len(lines), search))
        unneeded += len(seen)
    judged = sum(len(parts.judged) for parts in files)
    encodings = {parts.file.name: parts.file.encoding for parts in files}
    return Result(change.description, judged, unneeded, tests, runs, findings, sources, encodings)


def _finding(piece: Piece, lines: int, search: Search) -> Finding:
    if piece.kind == "delete" or (piece.kind == "try" and search.never_ran(piece)):
        reason = NEVER_RUNS if search.never_ran(piece) else UNNOTICED if piece.scope else UNUSED
        if piece.kind == "try":
            reason = "no test makes it catch anything"
    else:
        reason = REASONS[piece.kind]
    start = min(n for n in piece.deleted if n >= piece.start)
    code = piece.file.lines[start - 1].strip()
    # Around the body of an `if` only its first line goes, unless there is an `else`.
    end = start if piece.kind == "if" and lines == 1 else piece.end
    return Finding(piece.file.name, piece.start, end, lines, code, piece.kind, reason)


def as_text(result: Result, style: Callable[[str, str], str]) -> str:
    out: list[str] = []
    if not result.findings:
        return f"All {result.judged} lines of code you added are needed by a test."
    file = None
    wide = max(len(_place(f)) for f in result.findings)
    for finding in result.findings:
        if finding.file != file:
            file = finding.file
            out += ["", style("bold", file)] if out else [style("bold", file)]
        code = finding.code if len(finding.code) <= 48 else finding.code[:47] + "…"
        out.append(f"  {_place(finding):>{wide}}  {code:<48}  {style('dim', finding.reason)}")
    headline = f"{result.unneeded} of {result.judged} added lines ({result.percent:.0f}%)"
    out += [
        "",
        f"{style('bold', headline)} can go and all {result.tests} tests still pass.",
        "Each is code you do not need, or a test you do not have.",
    ]
    return "\n".join(out)


def _place(finding: Finding) -> str:
    if finding.start == finding.end:
        return str(finding.start)
    return f"{finding.start}-{finding.end}"


def as_json(result: Result) -> str:
    return json.dumps(
        {
            "judged_lines": result.judged,
            "unneeded_lines": result.unneeded,
            "percent": round(result.percent, 1),
            "tests": result.tests,
            "runs": result.runs,
            "findings": [vars(finding) for finding in result.findings],
            "not_judged": result.not_judged,
            "tests_left_out": result.left_out,
        },
        indent=2,
    )


def as_diff(result: Result) -> bytes:
    """The patch, with each file in its own encoding. Latin-1 stands for bytes here."""
    out: list[str] = []
    for path, sources in result.sources.items():
        name = path.encode().decode("latin-1")
        encoding = result.encodings[path]
        old, new = (_lines(s.encode(encoding).decode("latin-1")) for s in sources)
        for line in difflib.unified_diff(old, new, f"a/{name}", f"b/{name}"):
            out.append(line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n")
    return "".join(out).encode("latin-1")


def _lines(source: str) -> list[str]:
    """The lines as git sees them: `splitlines` also ends one at a form feed."""
    lines = [line + "\n" for line in source.split("\n")]
    lines[-1] = lines[-1][:-1]
    return lines if lines[-1] else lines[:-1]
