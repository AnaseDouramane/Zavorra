"""Split a change into pieces, for all the languages that tree-sitter reads.

The same as `zavorra.pieces` does for Python: a statement, a method, a branch, the `if` or the
`try` around some code. Only whole lines go, so what is left looks as it did.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Set
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath

from tree_sitter import Node

from zavorra.changes import ChangedFile, git
from zavorra.languages.grammar import Language
from zavorra.languages.grammar import words_of as _set
from zavorra.pieces import WORD, Piece, edited, margins

_DEFINITIONS = _set(
    "function_declaration generator_function_declaration class_declaration method_definition "
    "abstract_class_declaration enum_declaration method_declaration type_declaration function_item "
    "struct_item enum_item trait_item union_item impl_item mod_item constructor_declaration "
    "compact_constructor_declaration record_declaration interface_declaration struct_declaration "
    "annotation_type_declaration record_struct_declaration local_function_statement "
    "function_definition trait_declaration class_specifier struct_specifier method "
    "singleton_method class module property_declaration operator_declaration"
)
_WRAPPERS = {"export_statement": ("declaration", "value"), "template_declaration": ()}
_VARIABLES = {"lexical_declaration", "variable_declaration"}
_OUTSIDE = re.compile(  # whoever calls these need not be in the project
    r"^\s*(@Override\b|(\w+\s+)*override\b)", re.MULTILINE
)
_PLACES = {None, "body", "member"}  # the fields of a container that hold statements
_CLOSURE = 8  # statements that go together, at most

# A question about the system or the version that it runs on: one run sees only one answer.
_ELSEWHERE = re.compile(
    r"\bcfg!\(|\bruntime\.(GOOS|GOARCH|Version)\b|\bprocess\.(platform|arch|versions?)\b"
    r"|\bRuntimeInformation\.|\bOperatingSystem\.Is|\bSystem\.getProperty\(\"(os|java)\."
    r"|\bPHP_(OS\w*|VERSION\w*)\b|\bRUBY_(PLATFORM|ENGINE|VERSION)\b|\bwin_platform\?"
    r"|\b(is_?windows|is_?linux|is_?mac(os)?)\b",
    re.IGNORECASE,
)

_GUARD = re.compile(r"#ifndef\s+(\w+)\s*\n\s*#\s*define\s+\1\b")  # of a header
_PREPROCESSED = {"C#", "C", "C++"}
_RUST_TEST = re.compile(r"#\[(cfg|test|tokio::test|rstest)\b")


@dataclass(frozen=True)
class Probe:
    """Where to note that some lines run: `end` is there for an expression to wrap."""

    line: int
    column: int  # in bytes
    lines: frozenset[int]
    end: tuple[int, int] | None = None


class CodePieces:
    """The pieces of one file, and the source without some of them."""

    def __init__(
        self,
        file: ChangedFile,
        language: Language,
        moved: Set[str] = frozenset(),
        needed: Set[str] = frozenset(),
    ) -> None:
        """`needed` are the names that code has that is not for this computer."""
        self.file = file
        self._needed = needed
        self.language = language
        self._suffix = PurePosixPath(file.name).suffix
        self.root = language.parse(file.source, self._suffix)
        self._bytes = [line.encode() for line in file.lines]
        self._errors = _errors(self.root)
        self._read_tokens()
        self._comment = re.compile(language.comment)
        old = language.parse(file.old_source or "", self._suffix)
        self._old_names = Counter(name for name, _, _ in definitions(old, language))
        self._old_forms = {
            (name, form(node, language)) for name, _, node in definitions(old, language)
        }
        self.new = self.code & file.added - edited(file, self._is_code, best=True)
        self._new_definitions = self._find_new_definitions()
        self._ignored_lines: set[int] = set()
        # Lines for another system, or with another option.
        self._elsewhere = _between_ifs(file.lines) if language.name in _PREPROCESSED else set()
        self._import_lines: dict[int, frozenset[str]] = {}
        self._find_imports(self.root)
        self.judged: set[int] = set(self.new - self._same_as_before(moved))
        self.statements = self._items(self.root, None)
        self.judged -= self._ignored_lines | self._elsewhere
        reached = {n for top in self.statements for piece in top.walk() for n in piece.deleted}
        self.judged &= reached

    # What a piece of source looks like without some pieces

    def render(self, pieces: Iterable[Piece], blank: bool = False) -> str | None:
        """The source without `pieces`; None when the grammar has no way to read it.

        With `blank`, there are empty lines in their place, and nobody has checked it.
        """
        return self._render(list(pieces), blank, {})

    def _render(self, pieces: list[Piece], blank: bool, changed: dict[int, str]) -> str | None:
        """`changed` has lines that lose a part and stay."""
        gone = {n for piece in pieces for n in piece.deleted}
        gone |= self._useless_imports(gone)
        dedent: dict[int, int] = {}
        for piece in pieces:
            if piece.dedent:
                first, last, columns = piece.dedent
                for n in range(first, last + 1):
                    dedent[n] = dedent.get(n, 0) + columns
        result: list[str] = []
        kept: list[int] = []
        for n, line in enumerate(self.file.lines, 1):
            line = changed.get(n, line)
            if n in gone:
                if blank:
                    result.append("")
                continue
            columns = dedent.get(n, 0)
            if columns and n not in self._strings:
                line = line[min(columns, len(line) - len(line.lstrip())) :]
            result.append(line)
            kept.append(n)
        if not blank:
            spare = self._spare(result, kept)
            result = [line for index, line in enumerate(result) if index not in spare]
        source = "\n".join(result)
        if not blank and _errors(self.language.parse(source, self._suffix)) > self._errors:
            return None
        return source

    def _spare(self, lines: list[str], numbers: list[int]) -> set[int]:
        """The blank lines that are now at the edge of a block, or next to others."""
        spare: set[int] = set()
        before = -1  # the last line that is not blank
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            between = range(before + 1, index)
            if before >= 0 and between and index - before != numbers[index] - numbers[before]:
                gaps = [0]  # how long each was before they met
                for n in between:
                    gaps += [1] if numbers[n] != numbers[n - 1] + 1 else [gaps.pop() + 1]
                edge = _indentation(lines[before]) != _indentation(line)
                extra = len(between) - (0 if edge else max(gaps))
                new = [n for n in between if numbers[n] in self.file.added]
                spare.update(new[: max(0, extra)])
            before = index
        return spare

    def can_read(self, source: str) -> bool:
        """Whether it is still code in this language, as far as the grammar tells."""
        return _errors(self.language.parse(source, self._suffix)) <= self._errors

    def leaves_undefined(self, source: str, new: Iterable[Piece] | None = None) -> bool:
        """Whether something still uses a name that is gone, even if no test gets there."""
        return False  # the compiler tells

    def is_used(self, piece: Piece, others: Iterable[Piece]) -> bool:
        """Whether code that no test runs needs this definition, which no test runs either."""
        # What else could have failed? But a class can do with fewer methods.
        return self.language.compiled and all(child.scope for child in piece.children)

    def _useless_imports(self, gone: set[int]) -> set[int]:
        """Imports of names that only the lines now gone were using: some compilers refuse them."""
        useless = set()
        for line, names in self._import_lines.items():
            used = [self._uses[name] for name in names]
            if line not in gone and any(used) and all(lines <= gone for lines in used):
                useless.add(line)
        for start, end in self._import_blocks:
            inside = {n for n in range(start, end + 1) if n in self._import_lines}
            if inside and inside <= useless | gone:
                useless.update(range(start, end + 1))
        return useless

    # Reading the tree

    def _read_tokens(self) -> None:
        code: set[int] = set()
        strings: set[int] = set()
        tokens: set[int] = set()
        comments: set[int] = set()
        self._uses: dict[str, set[int]] = defaultdict(set)
        for leaf in leaves(self.root):
            first, last = leaf.start_point[0] + 1, _last_line(leaf)
            if _in_comment(leaf):
                comments.update(range(first, last + 1))
                continue
            tokens.update(range(first, last + 1))
            text = (leaf.text or b"").decode(errors="replace")
            if WORD.search(text) or re.search(r"\d", text):
                if leaf.type == "end":  # Ruby has no braces
                    continue
                code.update(range(first, last + 1))
                if first == last:
                    for word in WORD.findall(text):
                        self._uses[word].add(first)
        for node in walk(self.root):
            if re.search(r"string|template|heredoc|raw_text", node.type):
                strings.update(range(node.start_point[0] + 2, node.end_point[0] + 2))
        self.code = frozenset(code)
        self._comment_lines = frozenset(comments - tokens)
        self._strings = frozenset(strings)

    def _is_code(self, line: str) -> bool:
        return bool(line.strip()) and not self._comment.match(line.lstrip())

    def _find_imports(self, root: Node) -> None:
        self._import_blocks: list[tuple[int, int]] = []
        for node in walk(root):
            if node.type not in self.language.imports:
                continue
            start, end = _first_line(node), _last_line(node)
            self._ignored_lines.update(range(start, end + 1))
            specs = [n for n in walk(node) if n.type == "import_spec"] or [node]
            if len(specs) > 1 or specs[0] is not node:
                self._import_blocks.append((start, end))
            for spec in specs:
                if self._is_whole(spec, spec) and _first_line(spec) == _last_line(spec):
                    self._import_lines[_first_line(spec)] = _imported(spec, self.language)
        for lines in self._uses.values():
            lines -= self._ignored_lines | self._elsewhere

    def _find_new_definitions(self) -> set[int]:
        """New functions and types, though git may match some of their lines with old ones."""
        found: set[int] = set()
        for name, first, node in definitions(self.root, self.language):
            lines = self._code_in(_first_line(first), _last_line(node))
            if name not in self._old_names and len(lines & self.new) >= 0.7 * len(lines):
                found.add(node.id)
                self.new |= lines & self.file.added
        return found

    def _same_as_before(self, moved: Set[str]) -> set[int]:
        """New lines that change nothing when the program runs, or were elsewhere before."""
        same: set[int] = set()
        for name, first, node in definitions(self.root, self.language):
            means = form(node, self.language)
            if means in moved or (name, means) in self._old_forms:
                same |= self._code_in(_first_line(first), _last_line(node))
        for hunk in self.file.hunks:
            if hunk.old and _spelled(hunk.old) == _spelled(
                self.file.lines[hunk.start - 1 : hunk.end]
            ):
                same.update(range(hunk.start, hunk.end + 1))
        return same

    # Finding the pieces

    def children_of(self, container: Node) -> Iterator[tuple[Node, Node]]:
        """What a container holds, each with the first of the attributes above it."""
        first: Node | None = None
        after = -1  # the `case x:` that some begin with
        if container.type in self.language.branches:
            after = max((i for i, c in enumerate(container.children) if c.type == ":"), default=-1)
        for index, node in enumerate(container.children):
            if (
                index < after
                or not node.is_named
                or node.type in self.language.clauses
                or "comment" in node.type
                or node.type in self.language.labels
                or container.field_name_for_child(index) not in _PLACES
            ):
                continue
            first = first or node
            if node.type not in self.language.attributes:
                yield first, node
                first = None

    def _items(self, container: Node, scope: tuple[int, int] | None) -> list[Piece]:
        pieces: list[Piece] = []
        for first, node in self.children_of(container):
            pieces.extend(self._item(first, node, scope))
        if container.type == "statement_list" and self.language.name == "Go":
            self._add_closures(container, pieces)
        return pieces

    def _item(self, first: Node, node: Node, scope: tuple[int, int] | None) -> list[Piece]:
        start, end = _first_line(first), _last_line(node)
        if node.type in self.language.spaces:
            self._ignored_lines.add(start)
            return self._inside(node, scope)
        if node.type == "preproc_ifdef" and _GUARD.match(self._text(node, node)):
            return self._items(node, scope)
        if start in self._elsewhere and end in self._elsewhere:
            return []
        if self._is_for_elsewhere(first, node):
            self._elsewhere.update(range(start, end + 1))
            return []
        if self._is_ignored(first, node):
            self._ignored_lines.update(range(start, end + 1))
            return []
        if not any(n in self.judged for n in range(start, end + 1)):
            return []
        inside = self._inside(node, scope)
        if not self._elsewhere.isdisjoint(range(start, end + 1)):
            return inside  # some of it can matter where these tests do not run
        inner = _unwrapped(node)
        name = _name(inner)
        is_new = inner.id in self._new_definitions or self._is_new(start, end)
        names = frozenset({name} if name else _declared(inner))
        if (
            not is_new
            or not self._is_whole(first, node)
            or (scope is None and not self._needed.isdisjoint(_last_words(names)))
        ):
            return inside
        definition = _is_definition(inner)
        return [
            Piece(
                self.file, "delete", start, end, margins(self.file, start, end, self._is_comment),
                self._effect(inner), scope, names=names, definition=definition, children=inside,
                outside=_OUTSIDE.search(self._text(first, node)[:300]) is not None
                or (inner.type == "impl_item" and " for " in name)
                or not names.isdisjoint(_PROTOCOLS),
            )
        ]  # fmt: skip

    def _inside(self, node: Node, scope: tuple[int, int] | None) -> list[Piece]:
        """The pieces below a node, however deep: a callback has statements of its own."""
        if node.type in self.language.functions:
            scope = (_first_line(node), _last_line(node))
        pieces: list[Piece] = []
        if node.type in self.language.ifs:
            pieces.extend(self._if(node, scope))
        elif node.type in self.language.tries:
            pieces.extend(self._try(node, scope))
        if node.type in self.language.containers:
            pieces.extend(self._items(node, scope))
            return pieces
        for child in node.named_children:
            if child.type in self.language.branches and _said(child).startswith("#[cfg"):
                self._elsewhere.update(range(_first_line(child), _last_line(child) + 1))
            elif child.type in self.language.branches:
                pieces.extend(self._region(child, child, scope))
            elif child.type not in self.language.clauses and not self._is_else(node, child):
                pieces.extend(self._inside(child, scope))
        return pieces

    def _is_else(self, node: Node, child: Node) -> bool:
        return node.type in self.language.ifs and child in node.children_by_field_name(
            "alternative"
        )

    def _if(self, node: Node, scope: tuple[int, int] | None) -> list[Piece]:
        pieces: list[Piece] = []
        body = node.child_by_field_name("consequence") or node.child_by_field_name("body")
        if body is not None and not _jumps(body):
            pieces.extend(self._unwrap("if", node, body, body.named_children, scope))
        for clause in node.children_by_field_name("alternative"):
            keyword = clause
            if clause.type not in self.language.clauses:
                before = clause.prev_sibling
                if before is None or before.type != "else":
                    continue
                keyword = before
            pieces.extend(self._region(keyword, clause, scope))
        return pieces

    def _try(self, node: Node, scope: tuple[int, int] | None) -> list[Piece]:
        clauses = [child for child in node.named_children if child.type in self.language.clauses]
        final = any(child.type in {"finally_clause", "ensure"} for child in clauses)
        handlers: list[Piece] = []
        for clause in clauses:
            if len(clauses) > 1 or node.type == "body_statement":
                handlers.extend(self._region(clause, clause, scope))
            else:
                handlers.extend(self._inside(clause, scope))
        body = node.child_by_field_name("body")
        inner = body.named_children if body is not None else []
        if node.type == "begin" and not any(clause.type == "else" for clause in clauses):  # Ruby
            inner = [child for child in node.named_children if child not in clauses]
        if final or not inner or not clauses or node.type == "try_with_resources_statement":
            return handlers
        unwrapped = self._unwrap("try", node, body or node, inner, scope)
        for piece in unwrapped:
            piece.children = handlers
        return unwrapped or handlers

    def _region(self, first: Node, node: Node, scope: tuple[int, int] | None) -> list[Piece]:
        """A branch, from its keyword to its end."""
        inside = self._inside(node, scope)
        start, end = _first_line(first), _last_line(node)
        if not self._is_new(start, end) or not self._code_in(start, end) & self.judged:
            return inside
        if not self._elsewhere.isdisjoint(range(start, end + 1)):
            return inside
        before = self._bytes[start - 1][: first.start_point[1]].strip()
        after = self._bytes[end - 1].strip()
        if before == b"}":  # `} else {`: the brace of the last line takes the place of this one
            if start == end or not after.startswith(b"}"):
                return inside
            end -= 1
            deleted = frozenset(range(start, end + 1))
        elif before or not self._ends_line(node):
            return inside
        else:
            deleted = margins(self.file, start, end, self._is_comment)
        effect = self._below(node) or self._code_in(start, end)
        return [Piece(self.file, "delete", start, end, deleted, effect, scope, children=inside)]

    def _unwrap(
        self, kind: str, node: Node, body: Node, inner: list[Node], scope: tuple[int, int] | None
    ) -> list[Piece]:
        """Keep what is `inner` in a `try` or an `if` and take away what is around it."""
        start, end = _first_line(node), _last_line(node)
        if not inner or not self._is_whole(node, node):
            return []
        first, last = _first_line(inner[0]), _last_line(inner[-1])
        header = _first_line(body)
        if first <= max(start, header if body.children[0].type == "{" else start) or last >= end:
            return []
        around = [*range(start, first), *range(last + 1, end + 1)]
        wrapper = frozenset(n for n in around if n in self.code)
        if not wrapper <= self.new or not wrapper & self.judged:
            return []
        if kind == "try":
            effect = frozenset().union(
                *(self._below(c) for c in node.named_children if c.type in self.language.clauses)
            )
        else:
            effect = self._code_in(first, last)
        line, header_line = self.file.lines[first - 1], self.file.lines[start - 1]
        columns = _indentation(line) - _indentation(header_line)
        return [
            Piece(
                self.file, kind, start, end, frozenset(around), effect or wrapper, scope,
                dedent=(first, last, max(0, columns)),
            )
        ]  # fmt: skip

    def _add_closures(self, block: Node, pieces: list[Piece]) -> None:
        """Go refuses a variable that nothing uses: it has to go with the lines that use it."""
        items = [
            (node, piece)
            for node in block.named_children
            for piece in pieces
            if piece.kind == "delete" and piece.start == _first_line(node)
        ]
        for index, (node, piece) in enumerate(items):
            if node.type not in {"short_var_declaration", "var_declaration"}:
                continue
            names, together = set(_declared(node)), [piece]
            for other, later in items[index + 1 :]:
                if names & set(WORD.findall(self._text(other, other))):
                    names |= _declared(other)
                    together.append(later)
            if 1 < len(together) <= _CLOSURE:
                piece.children = [
                    Piece(
                        self.file, "delete", piece.start, piece.end,
                        frozenset().union(*(part.deleted for part in together)),
                        piece.body, piece.scope, names=piece.names,
                    ),
                    *piece.children,
                ]  # fmt: skip

    # Where to look at what runs

    @cached_property
    def probes(self) -> list[Probe]:
        """A place for each statement of the functions with something to judge."""
        found: list[Probe] = []
        self._find_probes(self.root, None, found)
        return found

    @cached_property
    def beginning(self) -> tuple[int, int] | None:
        """Before the first statement of the file."""
        for first, item in self.children_of(self.root):
            if self._text(item, item)[:5] not in _USE and item.type != "hash_bang_line":
                return _first_line(first), first.start_point[1]
        return None

    def _find_probes(self, node: Node, inside: bool | None, found: list[Probe]) -> None:
        if node.type in self.language.functions:
            head = self._text(node, node)[:200].split("{")[0]
            if re.search(r"\b(constexpr|consteval)\b", head) or (
                self.language.name == "Rust" and re.search(r"\bconst\s+(unsafe\s+)?fn\b", head)
            ):
                return
            lines = range(_first_line(node), _last_line(node) + 1)
            inside = any(n in self.judged for n in lines)
            body = node.child_by_field_name("body")
            if (
                inside
                and node.type == "arrow_function"
                and self._suffix != ".php"
                and body is not None
                and body.type != "statement_block"
            ):
                end = body.end_point
                own = self._code_in(_first_line(body), _last_line(body)) - self._below(body)
                found.append(
                    Probe(_first_line(body), body.start_point[1], own, (end[0] + 1, end[1]))
                )
        if node.type in self.language.containers and not (
            node.type.startswith("class") or node.type == "declaration_list"
        ):
            wanted = inside if inside is not None else not self.language.compiled
            for first, item in self.children_of(node) if wanted else ():
                if item.type in self.language.imports or item.type in self.language.ignored:
                    continue
                if item.type.startswith("preproc_"):
                    continue
                if item.type == "local_function_statement":  # often after the `return`
                    continue
                if item.type == "import_statement" or self._text(item, item)[:5] in _USE:
                    continue
                own = self._code_in(_first_line(first), _last_line(item)) - self._below(item)
                found.append(Probe(_first_line(first), first.start_point[1], own))
        for child in node.named_children:
            self._find_probes(child, inside, found)

    def _below(self, node: Node) -> frozenset[int]:
        """The lines of the statements inside a node, which run or not on their own."""
        key = node.id
        if key not in self._below_known:
            lines: set[int] = set()
            stack = list(node.named_children)
            if node.type in self.language.containers:
                stack = [item for _, item in self.children_of(node)]
                lines.update(n for i in stack for n in range(_first_line(i), _last_line(i) + 1))
                stack = []
            while stack:
                inner = stack.pop()
                body = inner.child_by_field_name("body")
                if (
                    inner.type == "arrow_function"
                    and body is not None
                    and body.type not in self.language.containers
                ):
                    lines.update(range(_first_line(body), _last_line(body) + 1))
                elif inner.type in self.language.containers and not (
                    inner.type.startswith("class")
                    or inner.type
                    in {"declaration_list", "interface_body", "field_declaration_list"}
                ):
                    for _, item in self.children_of(inner):
                        lines.update(range(_first_line(item), _last_line(item) + 1))
                else:
                    stack.extend(inner.named_children)
            self._below_known[key] = frozenset(n for n in lines if n in self.code)
        return self._below_known[key]

    @cached_property
    def _below_known(self) -> dict[int, frozenset[int]]:
        return {}

    @cached_property
    def outside(self) -> frozenset[int]:
        """The lines in no function: nobody can tell whether they run, so say that they do."""
        inside: set[int] = set()
        stack = [self.root]
        while stack:
            node = stack.pop()
            if node.type in self.language.functions:
                inside |= self._below(node)
            else:
                stack.extend(node.named_children)
        return self.code - inside

    @cached_property
    def heads(self) -> list[tuple[frozenset[int], frozenset[int]]]:
        """The first lines of each function and class, and those below. The inner ones first."""
        found = []
        for node in walk(self.root):
            if node.type in self.language.functions or _is_definition(node):
                below = self._below(node)
                own = self._code_in(_first_line(node), _last_line(node)) - below
                if own and below:
                    found.append((own, below))
        return sorted(found, key=lambda each: len(each[1]))

    # Lines

    def _effect(self, node: Node) -> frozenset[int]:
        """The lines that run when the statement does something, not only when it is reached."""
        own = self._code_in(_first_line(node), _last_line(node))
        if node.type == "expression_statement" and node.named_child_count == 1:
            node = node.named_children[0]  # an `if` is an expression in Rust
        if node.type in self.language.ifs and not node.child_by_field_name("alternative"):
            body = node.child_by_field_name("consequence") or node.child_by_field_name("body")
            return (self._below(body) if body is not None else own) or own
        if _is_definition(node):
            return self._below(node) or own
        return own

    def _is_for_elsewhere(self, first: Node, node: Node) -> bool:
        """Whether it is for another system or version, or with an option that can be off."""
        if any(_said(attribute).startswith("#[cfg") for attribute in _attributes(first, node)):
            return True
        if node.type == "expression_statement" and node.named_child_count == 1:
            node = node.named_children[0]
        if node.type not in self.language.ifs and not node.type.endswith("_modifier"):
            return False
        return _ELSEWHERE.search(_said(node.child_by_field_name("condition"))) is not None

    def _is_ignored(self, first: Node, node: Node) -> bool:
        language = self.language
        if node.type in language.ignored or node.type in language.imports:
            return True
        text = self._text(node, node)[:200]
        if re.match(language.ignored_text, text):
            return True
        if language.name == "Rust":
            return any(_RUST_TEST.match(_said(each)) for each in _attributes(first, node))
        return (
            language.name == "TypeScript"
            and node.type == "public_field_definition"
            and (node.child_by_field_name("value") is None)
        )

    def _is_comment(self, n: int) -> bool:
        return n in self._comment_lines

    def _is_whole(self, first: Node, node: Node) -> bool:
        """Whether nothing else is on the same lines."""
        line = self._bytes[first.start_point[0]]
        return not line[: first.start_point[1]].strip() and self._ends_line(node)

    def _ends_line(self, node: Node) -> bool:
        row, column = node.end_point
        if column == 0:
            return True
        rest = self._bytes[row][column:].decode(errors="replace").strip().lstrip(";,").strip()
        return not rest or re.match(r"//|/\*|#", rest) is not None

    def _text(self, first: Node, last: Node) -> str:
        source = self.root.text or b""
        return source[first.start_byte : last.end_byte].decode(errors="replace")

    def _code_in(self, start: int, end: int) -> frozenset[int]:
        return frozenset(n for n in range(start, end + 1) if n in self.code)

    def _is_new(self, start: int, end: int) -> bool:
        lines = self._code_in(start, end)
        return bool(lines) and lines <= self.new


_USE = {"'use ", '"use '}
_PROTOCOLS = _set(  # names that something outside the project calls
    "constructor toString toJSON valueOf render initialize to_s to_str to_h to_a to_json inspect "
    "each call hash eql? method_missing respond_to_missing? included inherited extended equals "
    "hashCode compareTo close run main init String Error Unwrap Is As MarshalJSON UnmarshalJSON "
    "MarshalText UnmarshalText MarshalYAML UnmarshalYAML ServeHTTP Read Write Close Len Less Swap "
    "Format GoString Scan Value Dispose ToString Equals GetHashCode CompareTo"
)
_MEMBERS = {"declaration_list", "interface_body", "field_declaration_list"}


def definitions(root: Node, language: Language) -> Iterator[tuple[str, Node, Node]]:
    """The functions and types that are not inside a function: name, first node, node."""
    stack: list[tuple[Node, str]] = [(root, "")]
    while stack:
        container, prefix = stack.pop()
        first: Node | None = None
        for child in container.named_children:
            if "comment" in child.type:
                continue
            first = first or child
            if child.type in language.attributes:
                continue
            node = _unwrapped(child)
            if _is_definition(node):
                name = f"{prefix}{_name(node)}"
                yield name, first, node
                if node.type not in language.functions:
                    stack.extend((inner, f"{name}.") for inner in _bodies(node))
            elif node.type in {"namespace_definition", "internal_module", "module", "namespace"}:
                stack.extend((inner, prefix) for inner in _bodies(node))
            elif node.type in language.containers:
                stack.append((node, prefix))
            first = None


def _last_words(names: Iterable[str]) -> set[str]:
    return {words[-1] for name in names if (words := WORD.findall(name))}


_CONDITIONS = {
    "Rust": r"#!?\[cfg(_attr)?\((?!\s*test\s*\))",
    "Go": r"^//(go:build|\s*\+build)\b",
    "C#": r"^\s*#if\b",
}
_SYSTEMS = re.compile(
    r"_(windows|linux|darwin|freebsd|netbsd|openbsd|dragonfly|solaris|illumos|plan9|js|wasm|wasip1"
    r"|aix|android|ios|unix|amd64|386|arm|arm64|riscv64|ppc64|ppc64le|mips\w*|s390x|loong64)\.go$"
)


def protected(root: Path, language: Language) -> frozenset[str]:
    """The names in files with code for some systems only: nobody compiles all of it here."""
    pattern = _CONDITIONS.get(language.name)
    if pattern is None:
        return frozenset()
    globs = [f"*{suffix}" for suffix in language.suffixes]
    names = git(root, "ls-files", "-z", "-co", "--exclude-standard", "--", *globs).split("\0")
    found: set[str] = set()
    for name in names:
        path = root / name
        if not name or language.is_test_file(name) or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if language.name == "Go" and _SYSTEMS.search(name):
            found.update(WORD.findall(text))
        elif re.search(pattern, text, re.MULTILINE):
            found.update(_conditional(text, language))
    return frozenset(found)


def _conditional(text: str, language: Language) -> set[str]:
    """The words of what a condition holds, or all of them where that is the whole file."""
    if language.name == "Go":
        return set(WORD.findall(text))
    if language.name == "C#":
        parts = re.findall(r"^\s*#if\b(.*?)^\s*#endif\b", text, re.MULTILINE | re.DOTALL)
        return set(WORD.findall("\n".join(parts)))
    found: set[str] = set()
    condition = re.compile(_CONDITIONS["Rust"])
    for node in walk(language.parse(text, language.suffixes[0])):
        if node.type in {"attribute_item", "inner_attribute_item"} and condition.match(_said(node)):
            if node.type == "inner_attribute_item" and node.parent and node.parent.parent is None:
                return set(WORD.findall(text))
            after = node.next_named_sibling
            while after is not None and after.type in {"attribute_item", "line_comment"}:
                after = after.next_named_sibling
            if after is not None:
                found.update(WORD.findall(_said(after)))
    return found


def _between_ifs(lines: list[str]) -> set[int]:
    """The lines from each `#if` to its `#endif`, and what only the preprocessor reads."""
    found: set[int] = set()
    open_ones: list[tuple[int, bool]] = []
    for n, line in enumerate(lines, 1):
        match = re.match(r"\s*#\s*(\w+)", line)
        if match is None:
            continue
        found.add(n)
        if match[1].startswith("if"):
            is_guard = _GUARD.match("\n".join(lines[n - 1 : n + 4]).lstrip()) is not None
            open_ones.append((n, is_guard))
        elif match[1] == "endif" and open_ones:
            start, is_guard = open_ones.pop()
            if not is_guard:
                found.update(range(start, n + 1))
    return found


def _said(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""


def _attributes(first: Node, node: Node) -> Iterator[Node]:
    """Those above a node, from the first."""
    each: Node | None = first
    while each is not None and each.id != node.id:
        yield each
        each = each.next_named_sibling


def moved_code(before: dict[str, str], after: dict[str, str], language: Language) -> set[str]:
    """What some definitions say that left a file for another."""

    def forms(files: dict[str, str]) -> Counter[str]:
        return Counter(
            form(node, language)
            for name, source in files.items()
            for _, _, node in definitions(
                language.parse(source, PurePosixPath(name).suffix), language
            )
        )

    old, new = forms(before), forms(after)
    return {means for means, count in old.items() if 0 < new[means] <= count}


def form(node: Node, language: Language) -> str:
    """What the code says, without its spaces and comments."""
    return " ".join(
        (leaf.text or b"").decode(errors="replace")
        for leaf in leaves(node)
        if "comment" not in leaf.type and leaf.type not in {";", ","}
    )


def _spelled(lines: Iterable[str]) -> list[str]:
    return re.findall(r"\w+|[^\w\s;,]", "\n".join(lines).replace('"', "'"))


def _bodies(node: Node) -> list[Node]:
    body = node.child_by_field_name("body")
    return [body] if body is not None else []


def _unwrapped(node: Node) -> Node:
    """The declaration in an `export` or below a `template <...>`."""
    if node.type == "template_declaration":
        return next((c for c in node.named_children if c.type in _DEFINITIONS), node)
    for name in _WRAPPERS.get(node.type, ()):
        if (inner := node.child_by_field_name(name)) is not None:
            return inner
    return node


def _function_value(node: Node) -> Node | None:
    """The one variable that a declaration gives a function: `const f = () => ...`."""
    declarators = [c for c in node.named_children if c.type == "variable_declarator"]
    if node.type in _VARIABLES and len(declarators) == 1:
        value = declarators[0].child_by_field_name("value")
        if value is not None and value.type in {
            "arrow_function", "function_expression", "generator_function", "class",
        }:  # fmt: skip
            return declarators[0]
    return None


def _is_definition(node: Node) -> bool:
    if node.type == "property_declaration":  # not a plain variable of a class in PHP
        return any(node.child_by_field_name(field) for field in ("accessors", "value"))
    return node.type in _DEFINITIONS or _function_value(node) is not None


def _name(node: Node) -> str:
    if not _is_definition(node):
        return ""
    found = (_function_value(node) or node).child_by_field_name("name")
    if found is None and (declarator := node.child_by_field_name("declarator")) is not None:
        while (deeper := declarator.child_by_field_name("declarator")) is not None:
            declarator = deeper
        found = declarator
    if found is None and node.type == "type_declaration":
        found = next(
            (n for spec in node.named_children if (n := spec.child_by_field_name("name"))), None
        )
    text = (found.text or b"").decode(errors="replace") if found is not None else ""
    if node.type == "impl_item":
        parts = [node.child_by_field_name(field) for field in ("trait", "type")]
        text = " for ".join((p.text or b"").decode() for p in parts if p is not None)
    receiver = node.child_by_field_name("receiver")
    if receiver is not None:
        kind = WORD.findall((receiver.text or b"").decode())
        text = f"{kind[-1] if kind else ''}.{text}"
    return text


def _declared(node: Node) -> frozenset[str]:
    """The names that a statement gives a value to."""
    found: set[str] = set()
    stack: list[tuple[Node, bool]] = [(node, False)]
    while stack:
        inner, names = stack.pop()
        if not inner.named_child_count and names:
            text = (inner.text or b"").decode(errors="replace")
            if WORD.fullmatch(text) and re.search(r"identifier|^name$|^constant$", inner.type):
                found.add(text)
        if inner.type == "assignment_expression":  # not a part of something: `a.b = 1`
            left = inner.child_by_field_name("left")
            if left is not None and left.type in {"identifier", "variable_name"}:
                stack.append((left, True))
        for index, child in enumerate(inner.children):
            if not child.is_named or child.type.endswith(("block", "body", "statement_list")):
                continue
            place = inner.field_name_for_child(index)
            if inner.type in _DECLARE and place in _TARGETS:
                stack.append((child, True))
            elif place not in _VALUES or (inner.type == "pair_pattern" and place == "value"):
                stack.append((child, names))
    return frozenset(found)


_DECLARE = {
    "variable_declarator", "short_var_declaration", "var_spec", "const_spec", "let_declaration",
    "init_declarator", "declaration", "const_item", "static_item", "assignment",
    "import_specifier", "import_clause", "namespace_import", "property_element", "const_element",
    "field_declaration",
}  # fmt: skip
_VALUES = {"key", "value", "right", "type", "default_value", "arguments"}
_TARGETS = {"name", "left", "pattern", "declarator", "alias", None}


def _imported(node: Node, language: Language) -> frozenset[str]:
    """The names that an import makes known, or none when it does not say."""
    text = (node.text or b"").decode(errors="replace")
    if language.name == "Go":
        alias = node.child_by_field_name("name")
        if alias is not None:
            name = (alias.text or b"").decode()
            return frozenset() if name in {"_", "."} else frozenset({name})
        parts = [part for part in text.strip('"`').split("/") if not re.fullmatch(r"v\d+", part)]
        return frozenset({re.sub(r"^go-|\.v\d+$|[-.]go$", "", parts[-1])} if parts else ())
    if "*" in text or language.name == "C#":
        return frozenset()
    text = re.sub(
        r"^(pub(\([^)]*\))?\s+)?(use|import)\s+(static\s+|function\s+|const\s+)?", "", text
    )
    names = set()
    for part in re.split(r"[{},;]", text):
        words = WORD.findall(part)
        if words and not re.search(r"(::|\\|\.)\s*$", part):
            names.add(words[-1])
    return frozenset(names)


def _jumps(body: Node) -> bool:
    """Whether a block ends where it leaves: without its `if`, what follows would never run."""
    last = body.named_children[-1] if body.named_children else body
    if last.type == "statement_list" and last.named_children:
        last = last.named_children[-1]
    if last.type == "expression_statement" and last.named_children:
        last = last.named_children[0]
    return re.match(r"(return|throw|raise|continue|break|goto|next)\b", last.type) is not None \
        or last.type.startswith(("return_", "throw_", "continue_", "break_", "goto_"))  # fmt: skip


def _errors(root: Node) -> int:
    if not root.has_error:
        return 0
    return sum(node.type == "ERROR" or node.is_missing for node in walk(root))


def walk(root: Node) -> Iterator[Node]:
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def _in_comment(leaf: Node) -> bool:
    node: Node | None = leaf
    while node is not None and node.parent is not None and node.type not in _BLOCKS:
        if "comment" in node.type:
            return True
        node = node.parent
    return False


_BLOCKS = {"program", "source_file", "block", "statement_block"}


def leaves(root: Node) -> Iterator[Node]:
    return (node for node in walk(root) if not node.child_count)


def _first_line(node: Node) -> int:
    return node.start_point[0] + 1


def _last_line(node: Node) -> int:
    row, column = node.end_point
    return row if column == 0 and row > node.start_point[0] else row + 1


def _indentation(line: str) -> int:
    return len(line) - len(line.lstrip())
