"""Code that no test runs can still need what is gone. In some languages only a name tells.

A compiler refuses a program that uses a function that is not there. Python, Ruby, PHP and
JavaScript find out when they get to the line: a test that never gets there says nothing. So
a definition stays as long as anything else in the project, tests aside, says its name.
"""

from __future__ import annotations

import ast
import re
import symtable
from collections.abc import Iterable, Iterator, Sequence, Set
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from zavorra.changes import ChangedFile, git, is_test_file
from zavorra.errors import ZavorraError
from zavorra.languages.grammar import language_of
from zavorra.meaning import INVALID
from zavorra.pieces import WORD

if TYPE_CHECKING:
    from tree_sitter import Node

MANY = 200  # names
MEMBER = "."  # before the names that only something else can have: `it.name`
_PATH = re.compile(r"[\w.:\\/#@-]+")  # a string that can name something: "package.module:name"
# Files that are not code in one of these languages, and name what is.
_TEMPLATES = (
    "html", "htm", "jinja", "jinja2", "j2", "erb", "haml", "slim", "twig", "phtml", "blade.php",
    "vue", "svelte", "astro", "ejs", "hbs", "jbuilder", "rake", "gemspec", "ru",
)  # fmt: skip
_SETTINGS = ("toml", "cfg", "ini", "yml", "yaml", "json", "xml", "neon")
_CODE = {"Python": ("py", "pyi"), "Ruby": ("rb",), "PHP": ("php",),
         "JavaScript": ("js", "mjs", "cjs", "jsx", "ts", "tsx", "mts", "cts")}  # fmt: skip
LANGUAGES = frozenset(_CODE)


class Names(NamedTuple):
    """Names of things, and of parts of things, which come with a dot before them."""

    defined: frozenset[str]
    used: frozenset[str]


def files_with(root: Path, names: Set[str], globs: Sequence[str]) -> list[str]:
    """The files that have one of some names in them."""
    if len(names) > MANY:
        return list(dict.fromkeys(path for path, _, _ in lines_with(root, names, globs)))
    words = [part for name in sorted(names) for part in ("-e", name)]
    try:
        found = git(root, "grep", "-lwFIz", "--untracked", *words, "--", *globs)
    except ZavorraError:  # it finds nothing
        return []
    return [name for name in found.split("\0") if name]


def lines_with(root: Path, names: Set[str], globs: Sequence[str]) -> Iterator[tuple[str, int, str]]:
    """The lines that have one of some names in them: the file, the number and the text.

    Git looks for each name in each line: with thousands of names that takes minutes.
    """
    if len(names) <= MANY:
        words = [part for name in sorted(names) for part in ("-e", name)]
        try:
            found = git(root, "grep", "-nwFIz", "--untracked", *words, "--", *globs)
        except ZavorraError:  # it finds nothing
            return
        for each in found.split("\n"):
            path, _, rest = each.partition("\0")
            number, _, text = rest.partition("\0")
            if number.isdigit():
                yield path, int(number), text
        return
    wanted = {word for name in names for word in WORD.findall(name)}
    for path in git(root, "ls-files", "-zco", "--exclude-standard", "--", *globs).split("\0"):
        try:
            data = (root / path).read_bytes() if path else b"\0"
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue
        for n, text in enumerate(data.decode("utf-8", "replace").split("\n"), 1):
            if not wanted.isdisjoint(WORD.findall(text)):
                yield path, n, text


class Mentions:
    """Whether what is gone had a name that something still says."""

    def __init__(self, root: Path, files: Iterable[ChangedFile]) -> None:
        self._files = {file.path: file for file in files if _family(file.name) in LANGUAGES}
        self._new = {
            path: _names(file.source, file.name).defined
            - _names(file.old_source or "", file.name).defined
            for path, file in self._files.items()
        }
        self._outside: set[str] = set()
        for family in sorted({_family(file.name) for file in self._files.values()}):
            names = {
                name
                for path, new in self._new.items()
                for name in new
                if _family(self._files[path].name) == family
            }
            if names:
                self._outside |= self._said(root, names, _CODE[family])

    def broken(self, sources: dict[Path, str]) -> bool:
        lost: set[str] = set()
        for path, file in self._files.items():
            source = sources.get(path)
            if source is not None and source != file.source and self._new[path]:
                lost |= self._new[path] - _names(source, file.name).defined
        if not lost:
            return False
        if lost & self._outside:
            return True
        return any(
            lost & _names(sources.get(path, file.source), file.name).used
            for path, file in self._files.items()
        )

    def _said(self, root: Path, names: set[str], suffixes: tuple[str, ...]) -> set[str]:
        """Those that files which did not change use."""
        plain = {name.lstrip(MEMBER) for name in names}
        globs = [f"*.{suffix}" for suffix in (*suffixes, *_TEMPLATES, *_SETTINGS)]
        said: set[str] = set()
        for name in files_with(root, plain, globs):
            path = root / name
            if path in self._files or is_test_file(name):
                continue
            try:
                source = path.read_text("utf-8", "replace")
            except OSError:
                continue
            said |= names & _names(source, name).used
        return said


def _family(name: str) -> str:
    language = language_of(name)
    return language.name if language else "Python"


@lru_cache(maxsize=4000)
def _names(source: str, name: str) -> Names:
    suffix = name.rpartition(".")[2]
    if suffix in _SETTINGS:
        words = set(re.findall(r"(?<=[.:\\#@])[A-Za-z_]\w*", source))
        return Names(frozenset(), frozenset(words | {MEMBER + word for word in words}))
    if name.endswith(tuple(f".{each}" for each in _TEMPLATES)):
        words = set(WORD.findall(source))
        return Names(frozenset(), frozenset(words | {MEMBER + word for word in words}))
    if suffix in _CODE["Python"]:
        return _python(source)
    language = language_of(name)
    if language is None:
        return Names(frozenset(), frozenset())
    root = language.parse(source, f".{suffix}")
    finders = {"PHP": _php, "Ruby": _ruby, "JavaScript": _javascript, "TypeScript": _javascript}
    defined: set[str] = set()
    used: set[str] = set()
    for is_use, found in finders[language.name](root) if language.name in finders else ():
        (used if is_use else defined).add(found)
    return Names(frozenset(defined), frozenset(used))


def _python(source: str) -> Names:
    try:
        tree = ast.parse(source)
    except INVALID:
        words = frozenset(WORD.findall(source))
        return Names(frozenset(), words | {MEMBER + word for word in words})
    defined: set[str] = set()
    used: set[str] = set()
    skip: set[int] = set()
    holders: list[ast.Module | ast.ClassDef] = [tree]
    holders += [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    for holder in holders:
        mark = MEMBER if isinstance(holder, ast.ClassDef) else ""
        stack: list[ast.stmt] = list(holder.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not (node.name.startswith("__") and node.name.endswith("__")):
                    defined.add(mark + node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {target.id for target in targets if isinstance(target, ast.Name)}
                defined |= {mark + name for name in names if not name.startswith("__")}
                if "__all__" in names and node.value is not None:
                    skip |= {id(part) for part in ast.walk(node.value)}
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                stack.extend(n for n in ast.iter_child_nodes(node) if isinstance(n, ast.stmt))
    used |= _read_in(source, tree)
    for each in ast.walk(tree):
        if isinstance(each, ast.Attribute):
            used |= {MEMBER + each.attr, each.attr}
        elif isinstance(each, ast.alias):
            used.add(each.name.rpartition(".")[2])
        elif isinstance(each, ast.keyword) and each.arg:
            used.add(MEMBER + each.arg)
        elif isinstance(each, ast.MatchClass):
            used |= {MEMBER + name for name in each.kwd_attrs}
        elif (
            isinstance(each, ast.Constant) and isinstance(each.value, str) and id(each) not in skip
        ):
            used |= _said_in(each.value)
    return Names(frozenset(defined), frozenset(used))


def _read_in(source: str, tree: ast.Module) -> set[str]:
    """The names that are read, without the variables that belong to a function."""
    try:
        tables = [symtable.symtable(source, "<source>", "exec")]
    except INVALID:
        return {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store)
        }
    read: set[str] = set()
    while tables:
        table = tables.pop()
        tables += table.get_children()
        anywhere = table.get_type() in {"module", "class"}
        for symbol in table.get_symbols():
            if symbol.is_referenced() and (
                anywhere or not (symbol.is_local() or symbol.is_free() or symbol.is_parameter())
            ):
                read.add(symbol.get_name())
    return read


def _said_in(text: str) -> set[str]:
    """What a string can name, such as in `getattr(it, "name")`."""
    if len(text) > 200 or not _PATH.fullmatch(text):
        return set()
    words = set(WORD.findall(text))
    return words | {MEMBER + word for word in words}


_PHP_DEFINES = {
    "function_definition", "method_declaration", "class_declaration", "interface_declaration",
    "trait_declaration", "enum_declaration", "const_element", "enum_case", "property_element",
    "property_promotion_parameter",
}  # fmt: skip


def _php(root: Node) -> Iterator[tuple[bool, str]]:
    stack = [root]
    while stack:
        node = stack.pop()
        kind = node.type
        children = node.named_children
        if kind in {"namespace_use_declaration", "namespace_definition"} or "comment" in kind:
            continue
        if kind in _PHP_DEFINES:
            name = node.child_by_field_name("name") or (children[0] if children else None)
            if name is not None:
                if not (text := _text(name).lstrip("$")).startswith("__"):
                    yield False, text
                children = [child for child in children if child.id != name.id]
        elif kind == "scoped_property_access_expression":
            name = node.child_by_field_name("name")
            yield True, _text(name).lstrip("$")
        elif kind == "variable_name":
            continue
        elif kind == "name":
            yield True, _text(node)
        elif kind in {"string_content", "string_value"}:
            for word in _said_in(_text(node)):
                yield True, word
        stack.extend(children)


def _ruby(root: Node) -> Iterator[tuple[bool, str]]:
    stack: list[tuple[Node, bool]] = [(root, False)]
    while stack:
        node, in_class = stack.pop()
        kind = node.type
        children = node.named_children
        if kind in {"method", "singleton_method", "class", "module"}:
            name = node.child_by_field_name("name")
            if name is not None:
                yield False, _text(name).rpartition("::")[2].rstrip("=")
                children = [child for child in children if child.id != name.id]
            in_class = kind in {"class", "module"}
        elif kind == "assignment" and (left := node.child_by_field_name("left")) is not None:
            if left.type == "constant":
                yield False, _text(left)
                children = [child for child in children if child.id != left.id]
        elif kind == "call" and in_class:
            # `attr_reader :name`, `has_many :names`: they make methods.
            for argument in _arguments(node):
                if argument.type == "simple_symbol":
                    yield False, _text(argument).lstrip(":")
                    if re.match(r"attr(_\w+)?$", _text(node.child_by_field_name("method"))):
                        children = []
        elif kind in {"identifier", "constant", "simple_symbol", "hash_key_symbol"}:
            yield True, _text(node).lstrip(":")
        elif kind == "string_content":
            for word in _said_in(_text(node)):
                yield True, word
        stack.extend((child, in_class and kind != "do_block") for child in children)


def _arguments(call: Node) -> list[Node]:
    arguments = call.child_by_field_name("arguments")
    return arguments.named_children if arguments is not None else []


def _javascript(root: Node) -> Iterator[tuple[bool, str]]:
    """Methods only: a function of another file comes with an import, and `Links` sees that."""
    stack = [root]
    while stack:
        node = stack.pop()
        kind = node.type
        children = node.named_children
        if kind in {"method_definition", "field_definition", "public_field_definition"}:
            name = node.child_by_field_name("name") or node.child_by_field_name("property")
            if name is not None and _text(name) != "constructor":
                yield False, MEMBER + _text(name)
                children = [child for child in children if child.id != name.id]
        elif kind in {"property_identifier", "private_property_identifier",
                      "shorthand_property_identifier_pattern"}:  # fmt: skip
            yield True, MEMBER + _text(node)
        elif kind == "string_fragment":
            for word in _said_in(_text(node)):
                yield True, word
        stack.extend(children)


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""
