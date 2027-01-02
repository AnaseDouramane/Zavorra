"""Statements that can be turned off while the program runs, so that a try has nothing to build.

In the languages with a compiler most of the time of a try goes into the build. So one build gets
all the new statements behind an `if` that asks a variable of the environment:

    if (P.on(3)) { count += 1; }

When the tests fail with a statement off, they fail without it too, and that is how most tries
end. When they pass, a true try without those lines has the last word: what compiles, and what a
linter says, is only seen there.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Set
from dataclasses import dataclass, field
from pathlib import Path, PurePath

from tree_sitter import Node

from zavorra.languages.code import CodePieces, walk
from zavorra.languages.grammar import words_of as _set
from zavorra.pieces import WORD

OFF = "ZAVORRA_OFF"  # the numbers of those that are off, with commas
FEW = 8  # lines: with so few, what cannot be off must have nothing to do with what is
# A name that they declare has to be there for the rest, and some can only be where they are.
_STAY = _set(
    "local_variable_declaration local_declaration_statement short_var_declaration var_declaration "
    "const_declaration type_declaration let_declaration const_item static_item function_item "
    "use_declaration macro_definition local_function_statement labeled_statement struct_item "
    "fallthrough_statement explicit_constructor_invocation enum_item impl_item trait_item "
    "empty_statement class_declaration record_declaration interface_declaration enum_declaration "
    "inner_attribute_item attribute_item assert_statement"
)
_LOOPS = _set(
    "for_statement while_statement do_statement foreach_statement enhanced_for_statement "
    "for_expression while_expression loop_expression"
)
_LEAVES = re.compile(
    r"(return|throw|break|continue|goto|yield|panic!|unreachable!|todo!|unimplemented!|bail!)"
    r"|(std::)?process::exit\b"
)
_CLOSURES = _set("lambda_expression closure_expression func_literal anonymous_method_expression")
_BLOCKS = _set("block constructor_body statement_list switch_block_statement_group switch_section")
_BOUND = re.compile(  # a name that a condition declares
    r"\b(?:is(?:\s+not)?|instanceof(?:\s+final)?|out)\s+[\w.<>\[\]?,]+\s+(\w+)|\blet\b"
)
_COMMON = _set(
    "if else return new var let mut int string bool boolean final for const null true false this "
    "self void nil func fn public private static long double char byte in of as async await"
)


@dataclass(frozen=True)
class Switch:
    lines: frozenset[int]  # when all of these are gone, it is off
    start: tuple[int, int]  # line and byte
    end: tuple[int, int]
    above: frozenset[int] = frozenset()  # the first lines of what it is in
    always: bool = False  # the condition of an `if`, which holds as long as this is off


def find_switches(parts: CodePieces) -> list[Switch]:
    """One for each new statement that compiles behind an `if`, as far as the syntax tells."""
    return [switch for switch in _Finder(parts).find() if switch.lines]


class _Finder:
    def __init__(self, parts: CodePieces) -> None:
        self.parts = parts
        self.language = parts.language
        self.is_rust = parts.language.name == "Rust"
        self.kept = self._last_ones()
        names = "|".join(sorted(map(re.escape, self._without_value())))
        self.sets = re.compile(rf"\b({names})\s*=(?!=)|\bout\s+({names})\b" if names else r"(?!)")

    def find(self) -> Iterator[Switch]:
        stack: list[tuple[Node, frozenset[int], bool]] = [(self.parts.root, frozenset(), False)]
        while stack:
            node, above, inside = stack.pop()
            if node.type in self.language.functions:
                if re.search(r"\bconst\s+(unsafe\s+)?fn\b", _text(node)[:200].split("{")[0]):
                    continue
                lines = range(node.start_point[0] + 1, node.end_point[0] + 2)
                inside = any(n in self.parts.judged for n in lines)
            if (
                node.type
                in self.language.functions | self.language.clauses | self.language.branches
            ):
                above |= {node.start_point[0] + 1}
            if inside and node.type in self.language.ifs:
                yield from self._of_if(node, above)
            if node.type not in self.language.containers:
                stack.extend((child, above, inside) for child in node.named_children)
                continue
            for first, item in self.parts.children_of(node):
                own = above | {first.start_point[0] + 1}
                stack.append((item, own, inside))
                if inside and node.type in _BLOCKS and first.id == item.id and self._fits(item):
                    yield Switch(self._lines(item), _place(item), _place(item, end=True), above)
            stack.extend(
                (child, above, inside)
                for child in node.named_children
                if child.type in self.language.clauses
            )

    def _fits(self, node: Node) -> bool:
        """Whether it compiles as all that is in an `if`, and the rest without it."""
        if node.id in self.kept or node.type in _STAY or node.type.startswith("preproc"):
            return False
        text = _text(node)
        if self.sets.search(text) or self._leaks(node):
            return False
        if not self.is_rust:
            return not re.match(r"yield\s+(?!return|break)", text)
        if _next(node) is not None or (text.endswith(";") and not _LEAVES.match(text)):
            return True
        return _gives_nothing(node.parent)

    def _leaks(self, node: Node) -> bool:
        """Whether what comes after it uses a name from its condition."""
        if self.is_rust:
            return False
        head = node.child_by_field_name("condition") if node.type not in {
            "expression_statement", "return_statement"
        } else node  # fmt: skip
        names = {found[1] for found in _BOUND.finditer(_text(head)) if found[1]} if head else set()
        after = _next(node)
        while names and after is not None:
            if not names.isdisjoint(WORD.findall(_text(after))):
                return True
            after = _next(after)
        return False

    def _of_if(self, node: Node, above: frozenset[int]) -> Iterator[Switch]:
        """Its condition, and its `else`."""
        condition = node.child_by_field_name("condition")
        body = node.child_by_field_name("consequence") or node.child_by_field_name("body")
        if condition is not None and body is not None and not _BOUND.search(_text(condition)):
            if condition.type == "parenthesized_expression" and condition.named_children:
                condition = condition.named_children[-1]
            inner = range(body.start_point[0] + 2, body.end_point[0] + 1)
            if body.type in _BLOCKS and len(inner):
                around = self._lines(node, without=inner)
                yield Switch(around, _place(condition), _place(condition, end=True), above, True)
        for clause in node.children_by_field_name("alternative")[:1]:
            other = clause
            if clause.type == "else_clause" and clause.named_children:
                other = clause.named_children[-1]
            if other.id in self.kept or (self.is_rust and not _gives_nothing(other)):
                continue
            # The line of the `else` can begin with the brace of what stays.
            inner = range(other.start_point[0] + 2, other.end_point[0] + 2)
            own = above | {node.start_point[0] + 1}
            if other.type == "block" and len(inner) > 1 and other.named_children:
                (line, column), (last, end) = _place(other), _place(other, end=True)
                lines = self._lines(other, without=range(line, line + 1), last=last - 1)
                if not self.sets.search(_text(other)):
                    yield Switch(lines, (line, column + 1), (last, end - 1), own)
            elif other.type in self.language.ifs and len(inner):
                line = other.start_point[0] + 1
                lines = self._lines(other, without=range(line, line + 1))
                if not self.sets.search(_text(other)):
                    yield Switch(lines, _place(other), _place(other, end=True), own)

    def _lines(self, node: Node, without: range = range(0), last: int = 0) -> frozenset[int]:
        """The lines of a node with code, or none when some of them are not new."""
        every = range(node.start_point[0] + 1, (last or node.end_point[0] + 1) + 1)
        lines = {n for n in every if n not in without and self.parts.file.lines[n - 1].strip()}
        code = lines & self.parts.code
        fine = code <= self.parts.new and code & self.parts.judged
        return frozenset(code) if fine else frozenset()

    def _without_value(self) -> set[str]:
        """The names that have no value at first: the compiler looks whether they get one."""
        found: set[str] = set()
        for node in walk(self.parts.root):
            text = _text(node) if node.type in _DECLARE else ""
            if node.type == "let_declaration":
                pattern = node.child_by_field_name("pattern")
                if node.child_by_field_name("value") is None:
                    found.update(WORD.findall(_text(pattern)) if pattern else ())
            elif node.type == "parameter":
                if re.match(r"(\[[^\]]*\]\s*)?out\b", text):
                    found.update(WORD.findall(text)[-1:])
            elif text and (node.type != "field_declaration" or re.search(r"\bfinal\b", text)):
                for inner in walk(node):
                    if inner.type == "variable_declarator" and "=" not in _text(inner):
                        found.update(WORD.findall(_text(inner))[:1])
        return found - {"mut"}

    def _last_ones(self) -> set[int]:
        """Where a function that gives something ends: it cannot go on after that."""
        found: set[int] = set()
        for node in walk(self.parts.root):
            if node.type == "switch_section":  # in C# it has to end with a jump
                _add_last(node, found)
            body = node.child_by_field_name("body")
            if node.type == "switch_rule":
                body = next((c for c in node.named_children if c.type == "block"), None)
            elif node.type not in self.language.functions:
                continue
            if body is None or body.type not in {"block", "constructor_body"}:
                continue
            gives = node.child_by_field_name("result") or node.child_by_field_name("return_type")
            if node.type == "switch_rule" or gives or self._gives_something(body):
                _add_last(body, found)
        return found

    def _gives_something(self, body: Node) -> bool:
        stack = [body]
        while stack:
            node = stack.pop()
            if node.type in {"return_statement", "return_expression"} and node.named_child_count:
                return True
            stack.extend(c for c in node.named_children if c.type not in self.language.functions)
        return any(child.type == "throw_statement" for child in _last(body))


_DECLARE = _set(
    "let_declaration local_variable_declaration local_declaration_statement field_declaration "
    "parameter"
)


def _add_last(block: Node, found: set[int]) -> None:
    """The last statement of a block, and the last ones of the blocks that it ends with."""
    stack = _last(block)
    while stack:
        node = stack.pop()
        found.add(node.id)
        if node.type not in _LOOPS | _CLOSURES:
            stack.extend(_last(node) if node.type in _BLOCKS else node.named_children)


def _last(block: Node) -> list[Node]:
    return [child for child in block.named_children if "comment" not in child.type][-1:]


def _gives_nothing(block: Node | None) -> bool:
    """Whether the value of a block of Rust is `()`, whatever it ends with."""
    while block is not None and (above := block.parent) is not None:
        if above.type in _LOOPS:
            return True
        if above.type == "function_item":
            return above.child_by_field_name("return_type") is None
        if above.type in {"let_declaration", "closure_expression"}:
            return False
        if above.type == "expression_statement" and _text(above).endswith(";"):
            return True
        if above.type == "block" and _next(block) is not None:
            return True
        block = above
    return False


def _next(node: Node) -> Node | None:
    after = node.next_named_sibling
    while after is not None and "comment" in after.type:
        after = after.next_named_sibling
    return after


def _place(node: Node, end: bool = False) -> tuple[int, int]:
    row, column = node.end_point if end else node.start_point
    return row + 1, column


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""


Gone = Mapping[Path, Set[int]]
Texts = Mapping[tuple[int, int], str]


@dataclass
class Board:
    """All the switches of a change, by number."""

    switches: dict[int, tuple[Path, Switch]] = field(default_factory=dict)
    broken: set[int] = field(default_factory=set)  # they do not compile, or tell nothing
    lines: dict[Path, list[str]] = field(default_factory=dict)
    functions: dict[Path, list[range]] = field(default_factory=dict)

    def add(self, path: Path, parts: CodePieces) -> None:
        self.lines[path] = parts.file.lines
        self.functions[path] = [
            range(node.start_point[0] + 1, node.end_point[0] + 2)
            for node in walk(parts.root)
            if node.type in parts.language.functions
        ]
        for switch in find_switches(parts):
            self.switches[len(self.switches) + 1] = (path, switch)

    def drop(self, path: Path) -> None:
        self.broken.update(n for n, (where, _) in self.switches.items() if where == path)

    @property
    def is_empty(self) -> bool:
        return self.switches.keys() <= self.broken

    def around(self, path: Path, texts: Texts, asks: str) -> dict[tuple[int, int], str]:
        """`texts`, and the switches of a file. `asks` is as `Toolchain.asks` tells."""
        before: dict[tuple[int, int], str] = defaultdict(str)
        after: dict[tuple[int, int], str] = defaultdict(str)
        for number, (where, switch) in self.switches.items():
            if where != path or number in self.broken:
                continue
            is_on = asks % number
            after[switch.start] += f"!{is_on} || (" if switch.always else f"if {is_on} {{ "
            before[switch.end] += ")" if switch.always else " }"
        places = before.keys() | after.keys() | texts.keys()
        return {at: before[at] + texts.get(at, "") + after[at] for at in places}

    def off(self, gone: Gone) -> frozenset[int]:
        """Those that are off when these lines are gone."""
        some: dict[int, tuple[Path, Switch]] = {
            number: (path, switch)
            for number, (path, switch) in self.switches.items()
            if number not in self.broken and switch.lines <= gone.get(path, frozenset())
        }
        covered = self._covered(some)
        # What is around it is gone and cannot be off: a `catch` with nothing in it is not that.
        return frozenset(
            number
            for number, (path, switch) in some.items()
            if switch.above.isdisjoint(gone[path] - covered[path])
        )

    def choose(self, gone: Gone, base: Gone) -> frozenset[int]:
        """What to turn off to see how it goes without these lines, when that can tell.

        `base`: those that are known not to be needed.
        """
        off = self.off(gone)
        new = off - self.off(base)
        fresh = {path: lines - base.get(path, frozenset()) for path, lines in gone.items()}
        if not new or sum(map(len, fresh.values())) > FEW:
            return off if new else frozenset()
        covered = self._covered({number: self.switches[number] for number in off})
        names: tuple[set[str], set[str]] = (set(), set())
        for path, lines in fresh.items():
            for n in lines:
                names[n in covered[path]].update(WORD.findall(self.lines[path][n - 1]))
        return frozenset() if (names[0] & names[1]) - _COMMON else off

    def covers(self, gone: Gone) -> bool:
        """Whether nothing else than what can be off is gone."""
        off = self.off(gone)
        covered = self._covered({number: self.switches[number] for number in off})
        return all(lines <= covered[path] for path, lines in gone.items())

    def _covered(self, some: Mapping[int, tuple[Path, Switch]]) -> dict[Path, set[int]]:
        covered: dict[Path, set[int]] = defaultdict(set)
        for path, switch in some.values():
            covered[path] |= switch.lines
        return covered

    def refuse(self, log: str) -> None:
        """Do without those that the compiler does not take, or without all if it is not clear."""
        before = len(self.broken)
        for path, line in errors_in(log, self.lines):
            mine = {
                number: switch
                for number, (where, switch) in self.switches.items()
                if where == path and number not in self.broken
            }
            around = [lines for lines in self.functions[path] if line in lines]
            inner = min(around, key=len, default=range(0))
            self.broken.update(number for number, s in mine.items() if s.start[0] in inner)
        if len(self.broken) == before:
            self.broken.update(self.switches)


def errors_in(log: str, files: Iterable[Path]) -> set[tuple[Path, int]]:
    """Where a compiler has found something wrong in these files."""
    found: set[tuple[Path, int]] = set()
    names: dict[str, list[Path]] = defaultdict(list)
    for path in files:
        names[path.name].append(path)
    if not names:
        return found
    some = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    place = re.compile(rf"([\w./\\:-]*[/\\])?(?<![\w.-])({some})(?::\[?|\()(\d+)")
    is_error = True
    for line in log.splitlines():
        if said := re.match(r"(error|warning)\b", line):  # of Rust, which tells where later
            is_error = said[1] == "error"
        if not is_error or re.search(r"\[WARNING\]|: warning\b", line):
            continue
        for match in place.finditer(line):
            parts = PurePath(re.sub(r"\\+", "/", match[1] or "")).parts
            same = {path: _same_end(path.parent.parts, parts) for path in names[match[2]]}
            best = max(same.values())
            found.update((path, int(match[3])) for path, many in same.items() if many == best)
    return found


def _same_end(one: tuple[str, ...], other: tuple[str, ...]) -> int:
    count = 0
    for mine, theirs in zip(reversed(one), reversed(other), strict=False):
        if mine != theirs:
            break
        count += 1
    return count
