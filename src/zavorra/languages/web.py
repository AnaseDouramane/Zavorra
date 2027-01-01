"""JavaScript and TypeScript: no compiler says that something still uses what is gone."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Set
from functools import lru_cache
from pathlib import Path, PurePosixPath

from tree_sitter import Node

from zavorra.changes import ChangedFile, git
from zavorra.errors import ZavorraError
from zavorra.languages.code import CodePieces, walk
from zavorra.languages.grammar import JAVASCRIPT, TYPESCRIPT, Language, language_of
from zavorra.languages.names import imported_names, unresolved
from zavorra.pieces import WORD, Piece

_MAKES = re.compile(r"\b(function|const|let|var|import|class|enum|namespace|require)\b")
SUFFIXES = (*JAVASCRIPT.suffixes, *TYPESCRIPT.suffixes, ".vue", ".svelte", ".astro")


class WebPieces(CodePieces):
    def __init__(
        self,
        file: ChangedFile,
        language: Language,
        moved: Set[str] = frozenset(),
        needed: Set[str] = frozenset(),
    ) -> None:
        super().__init__(file, language, moved, needed)
        self._undefined = unresolved(self.root)
        self._exports = self._export_lines()
        for piece in self.statements:
            if piece.scope is None and piece.names:
                piece.deleted |= self._exported_with(piece.names)
        self._find_specifiers()

    def leaves_undefined(self, source: str, new: Iterable[Piece] | None = None) -> bool:
        if new is not None and not any(self._makes_names(piece) for piece in new):
            return False
        return bool(self._unresolved_in(source) - self._undefined)

    def is_used(self, piece: Piece, others: Iterable[Piece]) -> bool:
        source = self.render([*others, piece])
        return source is not None and self.leaves_undefined(source)

    def render(self, pieces: Iterable[Piece], blank: bool = False) -> str | None:
        pieces = list(pieces)
        gone = {n for piece in pieces for n in piece.deleted}
        shorter: dict[int, str] = {}
        for piece in pieces:
            for name in piece.names if piece.scope is None else ():
                for n in self._exports.get(name, ()):
                    if n not in gone:
                        shorter[n] = _without(shorter.get(n, self.file.lines[n - 1]), name)
        for n, names in self._shared_imports.items():
            for name in names if n not in gone else ():
                if self._uses[name] and self._uses[name] <= gone | {n}:
                    shorter[n] = _without(shorter.get(n, self.file.lines[n - 1]), name)
        return self._render(pieces, blank, shorter)

    def _makes_names(self, piece: Piece) -> bool:
        return any(_MAKES.search(self.file.lines[n - 1]) for n in piece.deleted)

    def _unresolved_in(self, source: str) -> set[str]:
        return unresolved(self.language.parse(source, self._suffix))

    def _export_lines(self) -> dict[str, set[int]]:
        """Where the names stand that a list of exports gives to other files."""
        found: dict[str, set[int]] = defaultdict(set)
        for node in _export_lists(self.root):
            for item in node.named_children:
                if item.type == "shorthand_property_identifier":
                    found[_text(item)].add(item.start_point[0] + 1)
                elif item.type == "export_specifier" and (name := item.child_by_field_name("name")):
                    found[_text(name)].add(item.start_point[0] + 1)
        for n, line in enumerate(self.file.lines, 1):
            if match := re.match(r"\s*(?:module\.)?exports\.(\w+)\s*=\s*(\w+)\s*;?\s*$", line):
                found[match[2]].add(n)
        return found

    def _exported_with(self, names: Iterable[str]) -> frozenset[int]:
        """The lines that only say that these are exported."""
        return frozenset(
            n
            for name in names
            for n in self._exports.get(name, ())
            if n in self.file.added
            and re.fullmatch(
                rf"\s*({re.escape(name)}(\s+as\s+\w+)?\s*,?"
                rf"|(module\.)?exports\.\w+\s*=\s*{re.escape(name)}\s*;?)\s*",
                self.file.lines[n - 1],
            )
        )

    def _find_specifiers(self) -> None:
        """Imported names on a line of their own, and those that share one with others."""
        self._shared_imports: dict[int, list[str]] = defaultdict(list)
        imports = [node for node in self.root.named_children if node.type == "import_statement"]
        lines = {
            n for node in imports for n in range(node.start_point[0] + 1, node.end_point[0] + 2)
        }
        for uses in self._uses.values():
            uses -= lines
        for node in imports:
            for spec in walk(node):
                line = spec.start_point[0] + 1
                if spec.type != "import_specifier" or line not in self.file.added:
                    continue
                names = frozenset(imported_names(spec)) or frozenset(
                    {_text(spec.child_by_field_name("alias") or spec.child_by_field_name("name"))}
                )
                if self._is_whole(spec, spec):
                    self._import_lines[line] = names
                elif len(list(imported_names(node))) > 1:
                    self._shared_imports[line].extend(names)


class Links:
    """What the files of a project take from each other by name.

    A test sees that something is gone only when it loads the file that needs it.
    """

    def __init__(self, root: Path, files: Iterable[object]) -> None:
        self.files = {each.file.path: each for each in files if isinstance(each, WebPieces)}
        self._needed: dict[Path, set[str]] = defaultdict(set)  # by files that did not change
        self._stems = {path: _stem(path) for path in self.files}
        for path in self._importers(root):
            if path in self.files:
                continue
            for target, names in self._taken_by(path, path.read_text("utf-8", "replace")).items():
                self._needed[target] |= names

    def broken(self, sources: dict[Path, str]) -> bool:
        """Whether a file still takes from another what is not there any more."""
        missing = {}
        for path, parts in self.files.items():
            source = sources.get(path)
            if source is None or source == parts.file.source:
                continue
            lost = _exports(parts.file.source, path.suffix) - _exports(source, path.suffix)
            if lost & self._needed[path]:
                return True
            if lost:
                missing[path] = lost
        if not missing:
            return False
        for path, parts in self.files.items():
            taken = self._taken_by(path, sources.get(path, parts.file.source))
            if any(taken.get(target, set()) & lost for target, lost in missing.items()):
                return True
        return False

    def _importers(self, root: Path) -> list[Path]:
        if not self._stems:
            return []
        patterns = [part for stem in sorted(set(self._stems.values())) for part in ("-e", stem)]
        globs = [f"*{suffix}" for suffix in SUFFIXES]
        try:
            found = git(root, "grep", "-lwFIz", "--untracked", *patterns, "--", *globs)
        except ZavorraError:  # it finds nothing
            return []
        names = [name for name in found.split("\0") if name]
        return [
            root / name
            for name in names
            if not ((language := language_of(name)) and language.is_test_file(name))
        ]

    def _taken_by(self, path: Path, source: str) -> dict[Path, set[str]]:
        taken: dict[Path, set[str]] = defaultdict(set)
        for origin, names in _imports(source, path.suffix):
            stem = PurePosixPath(origin).name.split(".")[0] or "index"
            for target, name in self._stems.items():
                if target != path and (stem == name or _is_near(path, origin, target)):
                    taken[target].update(names)
        return taken


def _is_near(path: Path, origin: str, target: Path) -> bool:
    return (
        target.stem == "index"
        and origin.startswith(".")
        and ((path.parent / origin).resolve() == target.parent)
    )


def _stem(path: Path) -> str:
    return path.parent.name if path.stem == "index" else path.name.split(".")[0]


@lru_cache(maxsize=4000)
def _exports(source: str, suffix: str) -> frozenset[str]:
    """The names that a file gives to others."""
    root = _parse(source, suffix)
    names: set[str] = set()
    for node in root.named_children:
        if node.type != "export_statement":
            continue
        if any(child.type == "default" for child in node.children):
            names.add("default")
        declaration = node.child_by_field_name("declaration")
        if declaration is None:
            continue
        if (name := declaration.child_by_field_name("name")) is not None:
            names.add(_text(name))
        for child in declaration.named_children:
            if child.type == "variable_declarator" and (name := child.child_by_field_name("name")):
                names.update(WORD.findall(_text(name)))
    for listed in _export_lists(root):
        for item in listed.named_children:
            name = item.child_by_field_name("alias") or item.child_by_field_name("name")
            name = name or item.child_by_field_name("key") or item
            names.add(_text(name))
    names.update(re.findall(r"^\s*(?:module\.)?exports\.(\w+)\s*=", source, re.MULTILINE))
    return frozenset(names)


@lru_cache(maxsize=4000)
def _imports(source: str, suffix: str) -> tuple[tuple[str, frozenset[str]], ...]:
    """The files that a file loads, and the names that it takes from each."""
    found: list[tuple[str, frozenset[str]]] = []
    if suffix in {".vue", ".svelte", ".astro"}:
        source = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", source, re.DOTALL))
        suffix = ".ts"
    root = _parse(source, suffix)
    for node in walk(root):
        if node.type in {"import_statement", "export_statement"}:
            origin = node.child_by_field_name("source")
            if origin is None:
                continue
            names: set[str] = set()
            for inner in walk(node):
                if inner.type in {"import_specifier", "export_specifier"}:
                    names.add(_text(inner.child_by_field_name("name")))
                elif inner.type == "namespace_import" and inner.named_children:
                    space = re.escape(_text(inner.named_children[0]))
                    names.update(re.findall(rf"\b{space}\s*\??\.\s*(\w+)", source))
                elif inner.type == "import_clause" and any(
                    child.type == "identifier" for child in inner.named_children
                ):
                    names.add("default")
            found.append((_text(origin).strip("'\"`"), frozenset(names)))
        elif node.type == "variable_declarator":
            call = _text(node.child_by_field_name("value"))
            match = re.match(r"(?:await\s+)?(?:require|import)\(\s*['\"]([^'\"]+)['\"]\s*\)", call)
            pattern = node.child_by_field_name("name")
            if match is None or pattern is None:
                continue
            if pattern.type == "identifier":
                space = re.escape(_text(pattern))
                names = set(re.findall(rf"\b{space}\s*\??\.\s*(\w+)", source))
            else:
                names = {
                    _text(item.child_by_field_name("key") or item)
                    for item in pattern.named_children
                }
            found.append((match[1], frozenset(names)))
    return tuple(found)


def _parse(source: str, suffix: str) -> Node:
    return (language_of(f"x{suffix}") or JAVASCRIPT).parse(source, suffix)


def _export_lists(root: Node) -> list[Node]:
    """`{ ... }` in `module.exports = { ... }` and in `export { ... }`."""
    found = []
    for node in root.named_children:
        if node.type == "export_statement" and node.child_by_field_name("source") is None:
            found += [child for child in node.named_children if child.type == "export_clause"]
        elif node.type == "expression_statement" and node.named_children:
            inner = node.named_children[0]
            left, right = inner.child_by_field_name("left"), inner.child_by_field_name("right")
            if (
                inner.type == "assignment_expression"
                and re.fullmatch(r"(module\.)?exports", _text(left))
                and right is not None
                and right.type == "object"
            ):
                found.append(right)
    return found


def _without(line: str, name: str) -> str:
    """A list between braces without one of its names, or as it is when it is the only one."""
    one = rf"(?:(?:type\s+)?\w+\s+as\s+)?(?<![\w.]){re.escape(name)}(?![\w.])(?:\s+as\s+\w+)?"
    if (shorter := re.sub(rf"(\{{[^}}]*?){one}\s*,\s*", r"\1", line, count=1)) != line:
        return shorter
    return re.sub(rf",\s*{one}(\s*,?\s*\}})", r"\1", line, count=1)


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""
