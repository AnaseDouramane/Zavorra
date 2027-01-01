"""Split a change into the pieces that can be taken out one by one.

A piece is something a person could delete: a statement, an `except`, an `else`, the
`try:` around some code. Pieces are trees: when a function cannot go, the statements inside
it are tried next.
"""

from __future__ import annotations

import ast
import difflib
import io
import itertools
import re
import tokenize
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Set
from dataclasses import dataclass, field
from functools import cached_property
from typing import Protocol

from zavorra.changes import ChangedFile
from zavorra.meaning import (
    INVALID,
    Definition,
    definitions,
    definitions_in,
    header_meaning,
    is_beyond_tests,
    is_docstring,
    meaning,
    meaning_of,
    undefined_names,
)

_RETURN_NONE = ast.dump(ast.Return(ast.Constant(None)))
_BINDS = re.compile(r"=|\b(import|def|class|as|for|case|global|nonlocal|type|del)\b")
WORD = re.compile(r"[^\W\d]\w*")
_FREE_WORD = re.compile(r"(?<![.\w])\w+")  # not the attribute of something
FEW = 5  # names, to look for each by itself
_FAR = re.compile(r"\b(global|nonlocal|import \*)")
_JUMPS = (ast.Return, ast.Raise, ast.Continue, ast.Break)


@dataclass(eq=False)
class Piece:
    file: ChangedFile
    kind: str  # "delete", "try" (unwrapped) or "if" (unwrapped)
    start: int
    end: int
    deleted: frozenset[int]
    body: frozenset[int]  # when none of these lines runs, the piece never does anything
    scope: tuple[int, int] | None  # the function it is in
    dedent: tuple[int, int, int] | None = None  # first line, last line, columns
    names: frozenset[str] = frozenset()
    definition: bool = False
    children: list[Piece] = field(default_factory=list)
    outside: bool = False  # who calls it need not be in the project

    @cached_property
    def binds(self) -> bool:
        """Whether it may give a value to a name that the rest uses."""
        return any(_BINDS.search(self.file.lines[n - 1]) for n in self.deleted)

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(
            word for n in self.deleted for word in WORD.findall(self.file.lines[n - 1])
        )

    def walk(self) -> Iterator[Piece]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(eq=False)
class _Block:
    header: int
    statements: list[tuple[int, int]]
    has_docstring: bool


class Pieces(Protocol):
    """What there is to know about a changed file, in any language."""

    file: ChangedFile
    judged: set[int]
    statements: list[Piece]

    def render(self, pieces: Iterable[Piece], blank: bool = False) -> str | None: ...

    def leaves_undefined(self, source: str, new: Iterable[Piece] | None = None) -> bool: ...

    def is_used(self, piece: Piece, others: Iterable[Piece]) -> bool: ...


class FilePieces:
    """The pieces of one file, and the source without some of them."""

    def __init__(self, file: ChangedFile, moved: Set[str] = frozenset()) -> None:
        self.file = file
        self.tree = ast.parse(file.source)
        self.code = _code_lines(file, self.tree)
        self._strings = _string_lines(file.source)
        self._blocks: list[_Block] = []
        self._old = definitions_in(file.old_source or "")
        # Lines that were not there before, not even in another form.
        self.new = self.code & file.added - edited(file, _is_code)
        self._undefined = undefined_names(file.source)
        self._undefined_in: dict[tuple[int, int], set[str] | None] = {}  # function -> names
        self._reaches_far = _FAR.search(file.source) is not None
        self._new_definitions = self._find_new_definitions()
        # Those a test could care about.
        self.judged = self.new - self._same_as_before(moved)
        self.statements = self._block(self.tree.body, None, 0, "")
        # An argument added to a call that was there is in no piece: nobody can judge it.
        reached = {n for top in self.statements for piece in top.walk() for n in piece.deleted}
        self.judged &= reached

    # What a piece of source looks like without some pieces

    def render(self, pieces: Iterable[Piece], blank: bool = False) -> str | None:
        """The source without `pieces`, or None when that is not valid Python.

        With `blank`, nobody has checked that, and there are empty lines in their place: the
        rest keeps its line numbers, so the code of every other function is exactly the same.
        """
        pieces = list(pieces)
        gone = {n for piece in pieces for n in piece.deleted}
        dedent: dict[int, int] = {}
        insert: dict[int, str] = {}
        for piece in pieces:
            if piece.dedent:
                first, last, columns = piece.dedent
                for n in range(first, last + 1):
                    dedent[n] = dedent.get(n, 0) + columns
        for block in self._blocks:
            if block.has_docstring or block.header in gone:
                continue
            if all(self._is_gone(start, end, gone) for start, end in block.statements):
                first = block.statements[0][0]
                line = self.file.lines[first - 1]
                insert[first] = line[: len(line) - len(line.lstrip())] + "pass"
                insert[first] += "\r" if line.endswith("\r") else ""
        result: list[str] = []
        for n, line in enumerate(self.file.lines, 1):
            if n in insert:
                result.append(insert[n])
                if blank:
                    continue
            if n in gone:
                if blank:
                    result.append("")
                continue
            columns = dedent.get(n, 0)
            if columns and n not in self._strings:
                line = line[min(columns, len(line) - len(line.lstrip())) :]
            result.append(line)
        if not blank and self.file.lines[-2:] != ["", ""]:
            while result[-2:] == ["", ""]:
                result.pop()
        source = "\n".join(result)
        if blank:
            return source  # whoever runs it finds out
        try:
            compile(source, self.file.name, "exec", dont_inherit=True)
        except INVALID:
            return None
        return source

    def is_used(self, piece: Piece, others: Iterable[Piece]) -> bool:
        """Whether something uses a definition, when `others` are gone."""
        source = self.render([*others, piece])
        return source is not None and self.leaves_undefined(source)

    def leaves_undefined(self, source: str, new: Iterable[Piece] | None = None) -> bool:
        """Whether something still uses a name that is gone, even if no test gets there.

        `new` are the pieces to look at, in a `source` that has the lines where they were:
        without the others, it left nothing undefined.
        """
        if new is not None:
            new = list(new)
            words = set(_FREE_WORD.findall(source)) if len(new) > FEW else None
            if not any(self._may_leave_undefined(source, piece, words) for piece in new):
                return False
        try:
            return bool(undefined_names(source) - self._undefined)
        except INVALID:
            return True

    def _may_leave_undefined(self, source: str, piece: Piece, words: Set[str] | None) -> bool:
        """A look at one function, or for one name: much faster, and never wrong with "no"."""
        if not piece.binds:
            return False
        if self._reaches_far:
            return True
        if piece.scope is None:
            if piece.kind != "delete" or not piece.names:
                return True
            if words is not None:
                return not words.isdisjoint(piece.names)
            names = "|".join(map(re.escape, piece.names))
            return re.search(rf"(?<![.\w])(?:{names})\b", source) is not None
        start, end = piece.scope
        if piece.scope not in self._undefined_in:
            self._undefined_in[piece.scope] = _undefined_in(self.file.lines[start - 1 : end])
        before = self._undefined_in[piece.scope]
        after = _undefined_in(source.split("\n")[start - 1 : end])
        return before is None or after is None or not after <= before | self._undefined

    def _is_gone(self, start: int, end: int, gone: set[int]) -> bool:
        return all(n in gone for n in range(start, end + 1) if n in self.code)

    def _find_new_definitions(self) -> set[ast.stmt]:
        """New functions and classes, though git may match some of their lines with old ones."""
        found: set[ast.stmt] = set()
        for name, definition in definitions(self.tree.body):
            lines = self._code_in(*_span(definition))
            if name not in self._old and len(lines & self.new) >= 0.7 * len(lines):
                found.add(definition)
        for new in found:
            self.new |= self._code_in(*_span(new)) & self.file.added
        return found

    def _same_as_before(self, moved: Set[str]) -> set[int]:
        """New lines that change nothing when the program runs, or were elsewhere before."""
        same: set[int] = set()
        old_imports = {
            ast.dump(node)
            for node in _walk(self.file.old_source)
            if isinstance(node, (ast.Import, ast.ImportFrom))
        }
        for node in ast.walk(self.tree):
            if isinstance(node, ast.stmt) and (
                is_beyond_tests(node)
                or (
                    isinstance(node, (ast.Import, ast.ImportFrom)) and ast.dump(node) in old_imports
                )
            ):
                same.update(self._code_in(*_span(node)))
        for name, definition in definitions(self.tree.body):
            means = meaning(definition)
            last = definition.body[-1]
            if isinstance(last, ast.Return) and ast.dump(last) == _RETURN_NONE:
                same |= self._code_in(*_span(last))  # there for the reader
            if means in moved or means in self._old.get(name, ()):
                same.update(self._code_in(*_span(definition)))
            elif header_meaning(definition) in self._old.get(name, ()):
                start, _ = _span(definition)
                same.update(self._code_in(start, _span(definition.body[0])[0] - 1))
        whole = None
        for hunk in self.file.hunks:
            lines = set(range(hunk.start, hunk.end + 1))
            if self.file.old_source is None or lines & self.new <= same:
                continue
            whole = whole or meaning_of(self.file.source)
            rest = [*self.file.lines[: hunk.start - 1], *hunk.old, *self.file.lines[hunk.end :]]
            if meaning_of("\n".join(rest)) == whole:
                same |= lines
        return same

    # Finding the pieces

    def _block(
        self, body: list[ast.stmt], scope: tuple[int, int] | None, header: int, prefix: str
    ) -> list[Piece]:
        if not body:  # an empty file
            return []
        spans = [_span(node) for node in body]
        # `if x: return` shares its line with the header, which stays.
        first = self.file.lines[spans[0][0] - 1]
        if first[: len(first) - len(first.lstrip())] != first[: body[0].col_offset]:
            return []
        # `a = 1; b = 2` share a line with each other.
        shared = {n for a, b in itertools.pairwise(spans) if a[1] >= b[0] for n in (a[1], b[0])}
        documented = is_docstring(body[0])
        if header:
            self._blocks.append(_Block(header, spans[1:] if documented else spans, documented))
        pieces: list[Piece] = []
        for node, (start, end) in zip(body, spans, strict=True):
            if start not in shared and end not in shared:
                pieces.extend(self._statement(node, scope, prefix))
        return pieces

    def _statement(self, node: ast.stmt, scope: tuple[int, int] | None, prefix: str) -> list[Piece]:
        start, end = _span(node)
        if is_beyond_tests(node) or not self._judged_in(start, end):
            return []
        if isinstance(node, (ast.Import, ast.ImportFrom)) and self.file.name.endswith(
            "__init__.py"
        ):
            return []
        name = prefix + node.name if isinstance(node, Definition) else None
        inside = self._inside(node, scope, prefix)
        is_new = node in self._new_definitions if name else self._is_new(start, end)
        if not is_new:
            return inside
        return [
            Piece(
                self.file, "delete", start, end, self._with_margins(start, end),
                self._effect(node), scope, names=_defined(node),
                definition=name is not None, children=inside,
            )
        ]  # fmt: skip

    def _inside(self, node: ast.stmt, scope: tuple[int, int] | None, prefix: str) -> list[Piece]:
        if isinstance(node, Definition):
            inner = scope if isinstance(node, ast.ClassDef) else _span(node)
            return self._block(node.body, inner, node.lineno, f"{prefix}{node.name}.")
        pieces: list[Piece] = []
        if isinstance(node, (ast.Try, ast.TryStar)):
            pieces.extend(self._try(node, scope))
        elif isinstance(node, ast.Match):
            for case in node.cases:
                pieces.extend(
                    self._branch(case.pattern.lineno, case.body, scope, header=case.pattern.lineno)
                )
        elif isinstance(node, ast.If) and not isinstance(node.body[-1], _JUMPS):
            pieces.extend(self._unwrap("if", node, node.body, scope))
        body = getattr(node, "body", None)
        if isinstance(body, list):
            pieces.extend(self._block(body, scope, node.lineno, ""))
        orelse = getattr(node, "orelse", None)
        if isinstance(orelse, list) and orelse:
            pieces.extend(self._orelse(node, orelse, scope))
        return pieces

    def _orelse(
        self, node: ast.stmt, orelse: list[ast.stmt], scope: tuple[int, int] | None
    ) -> list[Piece]:
        first = orelse[0]
        if (
            isinstance(node, ast.If)
            and isinstance(first, ast.If)
            and self.file.lines[first.lineno - 1].lstrip().startswith("elif")
        ):
            inside = self._inside(first, scope, "")
            inside = [piece for piece in inside if piece.kind != "if"]
            return self._region(first.lineno, orelse, scope, inside)
        header = self._keyword_line("else", _span(first)[0])
        return self._branch(header, orelse, scope, header) if header else []

    def _try(self, node: ast.Try | ast.TryStar, scope: tuple[int, int] | None) -> list[Piece]:
        handlers: list[Piece] = []
        if len(node.handlers) > 1 or node.finalbody:
            for handler in node.handlers:
                handlers.extend(self._branch(handler.lineno, handler.body, scope, handler.lineno))
        else:
            for handler in node.handlers:
                handlers.extend(self._block(handler.body, scope, handler.lineno, ""))
        pieces = handlers
        if not node.finalbody and not node.orelse:
            unwrapped = self._unwrap("try", node, node.body, scope)
            for piece in unwrapped:
                piece.children = handlers
            pieces = unwrapped or handlers
        if node.finalbody:
            header = self._keyword_line("finally", _span(node.finalbody[0])[0])
            if header:
                pieces = pieces + self._branch(header, node.finalbody, scope, header)
        return pieces

    def _branch(
        self, start: int, body: list[ast.stmt], scope: tuple[int, int] | None, header: int
    ) -> list[Piece]:
        return self._region(start, body, scope, self._block(body, scope, header, ""))

    def _region(
        self, start: int, body: list[ast.stmt], scope: tuple[int, int] | None, inside: list[Piece]
    ) -> list[Piece]:
        end = _span(body[-1])[1]
        if not self._is_new(start, end) or not self._judged_in(start, end):
            return inside
        effect = frozenset().union(*(self._code_in(*_span(node)) for node in body))
        if self.file.lines[start - 1].lstrip().startswith("elif"):
            effect -= {start}
        margins = self._with_margins(start, end)
        return [Piece(self.file, "delete", start, end, margins, effect, scope, children=inside)]

    def _unwrap(
        self, kind: str, node: ast.stmt, body: list[ast.stmt], scope: tuple[int, int] | None
    ) -> list[Piece]:
        """Keep the body of a `try:` or an `if:` and take away what is around it."""
        start, end = _span(node)
        first, last = _span(body[0])[0], _span(body[-1])[1]
        if first <= node.lineno:
            return []
        around = [*range(start, first), *range(last + 1, end + 1)]
        around = [n for n in around if (n < first and n in self.code) or n > last]
        wrapper = frozenset(n for n in around if n in self.code)
        if not wrapper <= self.new or not wrapper & self.judged:
            return []
        effect = wrapper - {start}
        if isinstance(node, (ast.Try, ast.TryStar)):
            effect = frozenset().union(
                *(self._code_in(*_span(s)) for h in node.handlers for s in h.body)
            )
        elif isinstance(node, ast.If):
            effect = frozenset(range(first, last + 1)) & self.code
        columns = body[0].col_offset - node.col_offset
        return [
            Piece(
                self.file, kind, start, end, frozenset(around), effect, scope,
                dedent=(first, last, columns),
            )
        ]  # fmt: skip

    def _keyword_line(self, keyword: str, before: int) -> int | None:
        for n in range(before - 1, 0, -1):
            if n in self.code:
                line = self.file.lines[n - 1].strip()
                return n if line.startswith(keyword) and line[len(keyword) :].strip()[:1] == ":" \
                    else None  # fmt: skip
        return None

    # Lines

    def _code_in(self, start: int, end: int) -> frozenset[int]:
        return frozenset(n for n in range(start, end + 1) if n in self.code)

    def _is_new(self, start: int, end: int) -> bool:
        return self._code_in(start, end) <= self.new

    def _judged_in(self, start: int, end: int) -> frozenset[int]:
        return frozenset(n for n in range(start, end + 1) if n in self.judged)

    def _effect(self, node: ast.stmt) -> frozenset[int]:
        """The lines that run when the statement does something, not only when it is reached."""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return self._bodies(node.body)
        if isinstance(node, ast.ClassDef):
            methods = [
                inner
                for inner in ast.walk(node)
                if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            if methods and not node.decorator_list:
                return frozenset().union(*(self._bodies(method.body) for method in methods))
        if isinstance(node, ast.If) and not node.orelse:
            return self._bodies(node.body)
        return self._code_in(*_span(node))

    def _bodies(self, body: list[ast.stmt]) -> frozenset[int]:
        return self._code_in(_span(body[0])[0], _span(body[-1])[1])

    def _with_margins(self, start: int, end: int) -> frozenset[int]:
        lines = self.file.lines
        return margins(self.file, start, end, lambda n: lines[n - 1].lstrip().startswith("#"))


def _walk(source: str | None) -> Iterator[ast.AST]:
    try:
        yield from ast.walk(ast.parse(source or ""))
    except INVALID:
        return


def margins(
    file: ChangedFile, start: int, end: int, is_comment: Callable[[int], bool]
) -> frozenset[int]:
    """The statement with the comments above it and the blank lines it leaves behind."""
    lines, added = file.lines, file.added
    while start - 1 in added and is_comment(start - 1):
        start -= 1
    before, after = start, end
    while before - 1 in added and not lines[before - 2].strip():
        before -= 1
    while after + 1 in added and after < len(lines) - 1 and not lines[after].strip():
        after += 1
    if before == 1 and after < len(lines) - 1:
        return frozenset(range(1, after + 1))  # a file does not begin with blank lines
    # Keep the wider of the two gaps, so that what is left stays spaced as it was.
    if after < len(lines) - 1 and start - before >= after - end:
        return frozenset(range(start, after + 1))
    return frozenset(range(before, end + 1))


def edited(file: ChangedFile, is_code: Callable[[str], bool], best: bool = False) -> set[int]:
    """New lines that are old ones changed or indented differently: a rewrite adds nothing.

    With `best`, an old line became the new one most like it, not the first one that is.
    """
    found: set[int] = set()
    left: Counter[str] = Counter()
    for hunk in file.hunks:
        old = [line.strip() for line in hunk.old if is_code(line)]
        new = {n: file.lines[n - 1].strip() for n in range(hunk.start, hunk.end + 1)}
        new = {n: line for n, line in new.items() if re.search(r"\w", line)}
        for cutoff in (1.0, 0.6):  # the same line first, then the one it became
            if best and cutoff < 1:
                found |= _most_alike(old, {n: s for n, s in new.items() if n not in found}, cutoff)
                break
            for n, line in new.items():
                if n not in found and (match := difflib.get_close_matches(line, old, 1, cutoff)):
                    found.add(n)
                    old.remove(match[0])
        left.update(old)
    for n in sorted(file.added - found):  # moved further than one hunk
        line = file.lines[n - 1].strip()
        if len(line) > 12 and left[line] > 0:
            found.add(n)
            left[line] -= 1
    return found


def _most_alike(old: list[str], new: dict[int, str], cutoff: float) -> set[int]:
    pairs = []
    for position, line in enumerate(old):
        matcher = difflib.SequenceMatcher(b=line)
        for n, other in new.items():
            matcher.set_seq1(other)
            if matcher.real_quick_ratio() >= cutoff and matcher.quick_ratio() >= cutoff:
                pairs.append((matcher.ratio(), -n, position))
    taken: set[int] = set()
    found: set[int] = set()
    for ratio, n, position in sorted(pairs, reverse=True):
        if ratio >= cutoff and position not in taken and -n not in found:
            taken.add(position)
            found.add(-n)
    for position in sorted(taken, reverse=True):
        del old[position]
    return found


def _span(node: ast.AST) -> tuple[int, int]:
    start: int = node.lineno  # type: ignore[attr-defined]
    for decorator in getattr(node, "decorator_list", ()):
        start = min(start, decorator.lineno)
    return start, node.end_lineno  # type: ignore[attr-defined]


def _is_code(line: str) -> bool:
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _code_lines(file: ChangedFile, tree: ast.Module) -> frozenset[int]:
    """Lines with code on them: no blank lines, comments or docstrings."""
    code: set[int] = set()
    ignored = {
        tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
        tokenize.ENDMARKER, tokenize.ENCODING,
    }  # fmt: skip
    for token in tokenize.generate_tokens(io.StringIO(file.source).readline):
        if token.type not in ignored:
            code.update(range(token.start[0], token.end[0] + 1))
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and is_docstring(node):
            code.difference_update(range(*_span(node)), [_span(node)[1]])
    return frozenset(code)


def _string_lines(source: str) -> frozenset[int]:
    """Lines that begin inside a string, whose indentation is part of its value."""
    inside: set[int] = set()
    start = 0
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.STRING:
            inside.update(range(token.start[0] + 1, token.end[0] + 1))
        elif token.type == tokenize.FSTRING_START:
            start = start or token.start[0]
        elif token.type == tokenize.FSTRING_END and start:
            inside.update(range(start + 1, token.end[0] + 1))
            start = 0
    return frozenset(inside)


def _undefined_in(lines: list[str]) -> set[str] | None:
    """The names that a function gets from around it, or None when it is not valid."""
    try:
        return undefined_names("\n".join(["if 1:" if lines[0][:1].isspace() else "", *lines]))
    except INVALID:
        return None


def _defined(node: ast.stmt) -> frozenset[str]:
    if isinstance(node, Definition):
        return frozenset({node.name})
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return frozenset((a.asname or a.name).split(".")[0] for a in node.names)
    names: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        elif isinstance(n, (*Definition, ast.Import, ast.ImportFrom)):
            names |= _defined(n)
        elif isinstance(n, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            names.add(n.rest)
    return frozenset(names)
