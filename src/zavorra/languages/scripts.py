"""PHP and Ruby: a variable that nothing sets is an error only when the line runs."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Set

from tree_sitter import Node

from zavorra.changes import ChangedFile
from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import PHP, Language
from zavorra.pieces import Piece

_FUNCTIONS = {"function_definition", "method_declaration", "method", "singleton_method"}
_CLASSES = {"class_declaration", "trait_declaration", "enum_declaration", "class", "module"}
_KNOWN = {"this", "GLOBALS", "_GET", "_POST", "_SERVER", "_COOKIE", "_FILES", "_ENV", "_REQUEST",
          "_SESSION", "argv", "argc", "http_response_header"}  # fmt: skip
_RUBY_PARAMETERS = {
    "method_parameters", "block_parameters", "lambda_parameters", "destructured_parameter",
    "left_assignment_list", "destructured_left_assignment", "rest_assignment",
    "exception_variable", "splat_parameter", "hash_splat_parameter", "block_parameter",
}  # fmt: skip
_RUBY_NAMED = {"optional_parameter", "keyword_parameter", "as_pattern"}
_RUBY_PATTERNS = {"array_pattern", "find_pattern", "hash_pattern", "keyword_pattern",
                  "alternative_pattern", "in_clause"}  # fmt: skip


class ScriptPieces(CodePieces):
    def __init__(
        self,
        file: ChangedFile,
        language: Language,
        moved: Set[str] = frozenset(),
        needed: Set[str] = frozenset(),
    ) -> None:
        super().__init__(file, language, moved, needed)
        self._undefined = self._never_set(file.source)

    def leaves_undefined(self, source: str, new: Iterable[Piece] | None = None) -> bool:
        return bool(self._never_set(source) - self._undefined)

    def _never_set(self, source: str) -> set[tuple[str, str]]:
        root = self.language.parse(source, self._suffix)
        return _never_set(root, _php if self.language is PHP else _ruby)


class _Variables:
    def __init__(self) -> None:
        self.set: set[str] = set()
        self.used: dict[str, str] = {}  # and how for the first time


_Look = Callable[[Node, _Variables, _Variables], None]


def _never_set(root: Node, look: _Look) -> set[tuple[str, str]]:
    """The variables that something uses and nothing sets, each with the function it is in.

    In PHP a function can set a variable that it is called with: `preg_match($a, $b, $found)`.
    """
    places: dict[tuple[str, ...], _Variables] = {}
    stack: list[tuple[Node, tuple[str, ...], tuple[str, ...]]] = [(root, (), ())]
    while stack:
        node, place, around = stack.pop()
        if node.type in _CLASSES or node.type in _FUNCTIONS:
            name = node.child_by_field_name("name")
            place = (*around, _text(name) if name is not None else "")
            around = place if node.type in _CLASSES else around
        look(node, places.setdefault(place, _Variables()), places.setdefault(around, _Variables()))
        stack.extend((child, place, around) for child in reversed(node.named_children))
    return {
        ("::".join(place), name + how)
        for place, variables in places.items()
        for name, how in variables.used.items()
        if name not in variables.set
    }


def _php(node: Node, variables: _Variables, _: _Variables) -> None:
    parent = node.parent
    if node.type == "string_content" and parent is not None:
        call = parent.parent.parent.parent if parent.parent and parent.parent.parent else None
        if call is not None and _text(call.child_by_field_name("function")) == "compact":
            variables.used.setdefault(_text(node), "")
        return
    if node.type != "variable_name" or parent is None:
        return
    name = _text(node).lstrip("$")
    if name in _KNOWN or parent.type in {"scoped_property_access_expression", "property_element"}:
        return
    while parent.type in {"list_literal", "array_creation_expression", "array_element_initializer",
                          "by_ref", "pair"} and parent.parent is not None:  # fmt: skip
        node, parent = parent, parent.parent
    kind = parent.type
    left = parent.child_by_field_name("left")
    if (
        kind in {"simple_parameter", "variadic_parameter", "property_promotion_parameter",
                 "static_variable_declaration", "global_declaration", "catch_clause"}
        or (kind in {"assignment_expression", "reference_assignment_expression"} and left == node)
        or (kind == "augmented_assignment_expression" and left == node
            and any(child.type == "??=" for child in parent.children))
        or (kind == "foreach_statement" and node != parent.named_children[0])
        or (kind == "anonymous_function_use_clause" and node.type == "by_ref")
    ):  # fmt: skip
        variables.set.add(name)
    variables.used.setdefault(name, " given" if kind == "argument" else "")


def _ruby(node: Node, variables: _Variables, members: _Variables) -> None:
    parent = node.parent
    if parent is None:
        return
    if node.type == "instance_variable":
        place = members
    elif node.type == "identifier":
        place = variables
    elif node.type == "simple_symbol" and parent.parent is not None:
        method = _text(parent.parent.child_by_field_name("method"))
        if method in {"attr_reader", "attr_accessor"}:
            members.used.setdefault("@" + _text(node).lstrip(":"), "")
        return
    else:
        return
    name, kind = _text(node), parent.type
    left = parent.child_by_field_name("left")
    if (
        kind in _RUBY_PARAMETERS
        or (kind in _RUBY_NAMED and parent.child_by_field_name("name") == node)
        or (kind in _RUBY_PATTERNS and parent.child_by_field_name("body") != node)
        or (kind == "assignment" and left == node)
        or (kind == "operator_assignment" and left == node
            and any(child.type == "||=" for child in parent.children))
        or (kind == "for" and parent.child_by_field_name("pattern") == node)
    ):  # fmt: skip
        place.set.add(name)
    elif kind in {"call", "method", "singleton_method"} and (
        node in (parent.child_by_field_name("method"), parent.child_by_field_name("name"))
    ):
        return
    place.used.setdefault(name, "")


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""
