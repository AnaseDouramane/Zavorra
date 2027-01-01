"""Say what can go, and why."""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import Any

from zavorra.changes import Change
from zavorra.effects import NEVER, NOTHING, UNCHECKED, UNKNOWN, UNUSED, WORK, Effect
from zavorra.pieces import Piece, Pieces
from zavorra.printable import in_line, printable
from zavorra.search import Search

NEVER_RUNS = "no test runs it"
UNNOTICED = "tests run it, none fails without it"
NOT_NEEDED = "no test fails without it"
REASONS = {
    "if": "tests pass without the condition",
    "try": "tests pass without the try",
}
EFFECTS = {
    NOTHING: "tests run it, and it changes nothing",
    WORK: "same results without it, with more work",
}
MANY = 20  # calls, to be worth a word
MANY_FAIL = 0.1  # part of the tests
KINDS = {  # for the last lines, after the number of lines of each kind
    UNUSED: "used by nothing that stays",
    NOTHING: "run in tests, with no effect",
    WORK: "run in tests, only to save work",
    UNCHECKED: "run in tests, with an effect that none checks",
    NEVER: "not run in any test",
    UNKNOWN: "run in tests, which pass without them",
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
    effect: str = UNKNOWN
    detail: str = ""  # what changes without it
    test: str = ""  # one where that can be seen
    alone: bool = True  # not only when the other lines go too
    example: dict[str, Any] | None = None  # a call in which it matters
    tried: int = 0  # other calls in which it does not


@dataclass
class Result:
    description: str
    judged: int = 0
    unneeded: int = 0
    tests: int = 0
    failing: int = 0  # tests that fail with nothing taken out
    runs: int = 0
    findings: list[Finding] = field(default_factory=list)
    sources: dict[str, tuple[str, str]] = field(default_factory=dict)  # file -> before, after
    encodings: dict[str, str] = field(default_factory=dict)
    not_judged: list[str] = field(default_factory=list)  # files that no test imports
    left_out: list[str] = field(default_factory=list)  # tests that do not pass every time
    not_seen: list[str] = field(default_factory=list)  # tests that look at the files on disk
    complete: bool = True  # not stopped before the end
    passing: dict[str, list[str]] = field(default_factory=dict)  # the tests, by language

    @property
    def percent(self) -> float:
        return 100 * self.unneeded / self.judged if self.judged else 0.0

    def add(self, language: str, other: Result) -> None:
        """What was found in the files of one language."""
        self.judged += other.judged
        self.unneeded += other.unneeded
        self.tests += other.tests
        self.failing += other.failing
        self.runs += other.runs
        self.findings += other.findings
        self.sources |= other.sources
        self.encodings |= other.encodings
        self.not_judged += other.not_judged
        self.left_out += other.left_out
        self.not_seen += other.not_seen
        self.complete = self.complete and other.complete
        if other.passing:
            self.passing[language] = other.passing[""]


def summarize(
    change: Change,
    files: Sequence[Pieces],
    search: Search,
    effects: Mapping[Piece, Effect],
    runs: int,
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
            for start, end, count in _places(piece, lines):
                findings.append(_finding(piece, start, end, count, search, effects.get(piece)))
        unneeded += len(seen)
    judged = sum(len(parts.judged) for parts in files)
    encodings = {parts.file.name: parts.file.encoding for parts in files}
    tests = len(search.tests - search.runner.also)
    return Result(
        change.description, judged, unneeded, tests, runs=runs, findings=findings,
        sources=sources, encodings=encodings,
        left_out=sorted(search.dropped), complete=search.complete,
        passing={"": sorted(search.tests)},
    )  # fmt: skip


def _places(piece: Piece, lines: Set[int]) -> list[tuple[int, int, int]]:
    """First line, last line and lines to count of each part of a piece."""
    if not lines:
        return []
    beyond = sorted(n for n in lines if n > piece.end)
    if piece.kind != "delete" or not beyond:
        # Around the body of an `if` only its first line goes, unless there is an `else`.
        only = piece.kind == "if" and len(lines) == 1
        return [(piece.start, piece.start if only else piece.end, len(lines))]
    # A variable, and further down all that uses it.
    places = [(piece.start, piece.end, len(lines) - len(beyond))]
    for line in beyond:
        start, end, count = places[-1]
        between = range(end + 1, line)
        if all(n in piece.deleted or not piece.file.lines[n - 1].strip() for n in between):
            places[-1] = start, line, count + 1
        else:
            places.append((line, line, 1))
    return [place for place in places if place[2]]


def _finding(
    piece: Piece, start: int, end: int, lines: int, search: Search, effect: Effect | None
) -> Finding:
    effect = effect or Effect(NEVER if search.never_ran(piece) else UNKNOWN)
    if piece.kind == "delete" or (piece.kind == "try" and search.never_ran(piece)):
        reason = NEVER_RUNS if search.never_ran(piece) else UNNOTICED if piece.scope else NOT_NEEDED
        if piece.kind == "try":
            reason = "no test makes it catch anything"
    else:
        reason = REASONS[piece.kind]
    if effect.kind == UNUSED:
        reason = effect.detail
    if effect.kind == UNCHECKED:
        reason = f"no test checks: {effect.detail}"
    reason = EFFECTS.get(effect.kind, reason)
    if not effect.alone:
        reason += ", once the others are gone"
    if effect.tried >= MANY and effect.example is None:
        reason += f", nor in {effect.tried} other calls"
    return Finding(
        piece.file.name,
        start,
        end,
        lines,
        piece.file.lines[min(n for n in piece.deleted if n >= start) - 1].strip(),
        piece.kind,
        reason,
        effect.kind,
        effect.detail,
        effect.test,
        effect.alone,
        effect.example,
        effect.tried,
    )


def as_text(result: Result, style: Callable[[str, str], str]) -> str:
    out: list[str] = []
    if not result.findings:
        if not result.complete:
            return "Nothing found until it was stopped."
        return f"All {result.judged} lines of code you added are needed by a test."
    file = None
    wide = max(len(_place(f)) for f in result.findings)
    for finding in result.findings:
        if finding.file != file:
            file = finding.file
            out += ["", style("bold", in_line(file))] if out else [style("bold", in_line(file))]
        code = printable(finding.code)
        code = code if len(code) <= 48 else code[:47] + "…"
        out.append(
            f"  {_place(finding):>{wide}}  {code:<48}  {style('dim', in_line(finding.reason))}"
        )
        if finding.example:
            out.append(f"  {'':>{wide}}    {in_line(_example(finding.example))}")
    tests = f"all {result.tests} tests still pass" if result.tests > 1 else "the test still passes"
    headline = f"{result.unneeded} of {result.judged} added lines ({result.percent:.0f}%)"
    out += [
        "",
        f"{style('bold', headline)} can go and {tests}.",
        *_kinds(result),
        "Each is code you do not need, or a test you do not have.",
    ]
    if result.failing > MANY_FAIL * (result.tests + result.failing):
        what = f"{result.failing} tests fail" if result.failing > 1 else "a test fails"
        out.append(f"But {what} with nothing taken out: the code only that needs is listed, too.")
    if not result.complete:
        out.append("This is what was found until it was stopped: there can be more.")
    return "\n".join(out)


def _example(example: dict[str, Any]) -> str:
    what = "changes only the error" if example["only_error"] else "matters"
    return f"{what} with {example['call']}: {example['with']}, without it {example['without']}"


def _kinds(result: Result) -> list[str]:
    count: Counter[str] = Counter()
    for finding in result.findings:
        count[finding.effect] += finding.lines
    if set(count) <= {UNKNOWN}:
        return []
    known = [(count[kind], text) for kind, text in KINDS.items() if count[kind]]
    wide = max((len(str(number)) for number, _ in known), default=0)
    return [f"  {number:>{wide}} {text}" for number, text in known]


def _place(finding: Finding) -> str:
    if finding.start == finding.end:
        return str(finding.start)
    return f"{finding.start}-{finding.end}"


def as_annotations(result: Result) -> str:
    """For GitHub Actions, which shows them next to the lines of the pull request."""
    out = []
    for finding in result.findings:
        name = _escaped(finding.file).replace(",", "%2C").replace(":", "%3A")
        text = _escaped(f"{finding.reason[0].upper()}{finding.reason[1:]}")
        out.append(
            f"::notice file={name},line={finding.start},endLine={finding.end},"
            f"title=No test needs this::{text}"
        )
    return "\n".join(out)


def _escaped(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def as_json(result: Result) -> str:
    return json.dumps(
        {
            "judged_lines": result.judged,
            "unneeded_lines": result.unneeded,
            "percent": round(result.percent, 1),
            "tests": result.tests,
            "tests_failing": result.failing,
            "runs": result.runs,
            "findings": [vars(finding) for finding in result.findings],
            "not_judged": result.not_judged,
            "tests_left_out": result.left_out,
            "tests_not_seen": result.not_seen,
            "complete": result.complete,
        },
        indent=2,
    )


def as_diff(result: Result) -> bytes:
    """The patch, with each file in its own encoding. Latin-1 stands for bytes here."""
    out: list[str] = []
    for path, sources in result.sources.items():
        encoding = result.encodings[path]
        old, new = (_lines(s.encode(encoding).decode("latin-1")) for s in sources)
        was, now = (_quoted(f"{side}/{path}").encode().decode("latin-1") for side in "ab")
        for line in difflib.unified_diff(old, new, was, now):
            out.append(line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n")
    return "".join(out).encode("latin-1")


def _quoted(name: str) -> str:
    """A name as git writes it: in quotes when it has letters that could be something else."""
    if not re.search(r'[\x00-\x1f\x7f"\\]', name):
        return name
    name = re.sub(r'["\\]', r"\\\g<0>", name)
    return '"' + re.sub(r"[\x00-\x1f\x7f]", lambda m: f"\\{ord(m[0]):03o}", name) + '"'


def _lines(source: str) -> list[str]:
    """The lines as git sees them: `splitlines` also ends one at a form feed."""
    lines = [line + "\n" for line in source.split("\n")]
    lines[-1] = lines[-1][:-1]
    return lines if lines[-1] else lines[:-1]
