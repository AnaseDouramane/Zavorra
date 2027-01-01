"""Which names JavaScript and TypeScript code uses, and nothing in it makes."""

from __future__ import annotations

from collections.abc import Iterator

from tree_sitter import Node

_FUNCTIONS = {
    "function_declaration", "function_expression", "generator_function_declaration",
    "generator_function", "arrow_function", "method_definition", "function_signature",
    "method_signature", "abstract_method_signature", "function_type", "constructor_type",
    "call_signature", "construct_signature",
}  # fmt: skip
_BLOCKS = {
    "program", "statement_block", "for_statement", "for_in_statement", "catch_clause",
    "switch_body", "class_body", "class", "class_declaration", "abstract_class_declaration",
    "interface_declaration", "type_alias_declaration", "mapped_type_clause", "conditional_type",
    "infer_type",
}  # fmt: skip
_NAMED = {  # they put their name around them
    "function_declaration", "generator_function_declaration", "class_declaration",
    "abstract_class_declaration", "interface_declaration", "type_alias_declaration",
    "enum_declaration", "function_signature", "internal_module", "module",
}  # fmt: skip
_NAMES = {"identifier", "type_identifier", "shorthand_property_identifier"}
_PATTERNS = {"identifier", "type_identifier", "shorthand_property_identifier_pattern"}


class _Scope:
    def __init__(self, around: _Scope | None, is_function: bool) -> None:
        self.around = around
        self.is_function = is_function
        self.names: set[str] = set()

    def knows(self, name: str) -> bool:
        scope: _Scope | None = self
        while scope is not None:
            if name in scope.names:
                return True
            scope = scope.around
        return False

    def function(self) -> _Scope:
        scope = self
        while not scope.is_function and scope.around is not None:
            scope = scope.around
        return scope


def unresolved(root: Node) -> set[str]:
    """The names that come from nowhere: those of the platform, and mistakes."""
    used: list[tuple[str, _Scope]] = []
    top = _Scope(None, True)
    stack: list[tuple[Node, _Scope]] = [(child, top) for child in root.named_children]
    while stack:
        node, scope = stack.pop()
        kind = node.type
        if kind in _NAMED and (name := node.child_by_field_name("name")) is not None:
            scope.names.add(_text(name))
        skip: set[int] = set()
        if kind in _FUNCTIONS or kind in _BLOCKS:
            scope = _Scope(scope, kind in _FUNCTIONS)
            if kind in {"function_expression", "generator_function", "class"}:
                skip |= _bind(node.child_by_field_name("name"), scope)
            skip |= _bind(node.child_by_field_name("parameter"), scope)
            if kind == "for_in_statement" and node.child_by_field_name("kind") is not None:
                skip |= _bind(node.child_by_field_name("left"), scope)
        elif kind == "variable_declarator":
            is_var = node.parent is not None and node.parent.type == "variable_declaration"
            place = scope.function() if is_var else scope
            skip |= _bind(node.child_by_field_name("name"), place)
        elif kind in {"required_parameter", "optional_parameter"}:
            skip |= _bind(node.child_by_field_name("pattern"), scope)
        elif kind == "formal_parameters":
            for child in node.named_children:
                if child.type not in {"required_parameter", "optional_parameter"}:
                    skip |= _bind(child, scope)
        elif kind == "type_parameter":
            skip |= _bind(node.child_by_field_name("name"), scope)
        elif kind == "infer_type" or (kind == "mapped_type_clause"):
            skip |= _bind(node.named_children[0] if node.named_children else None, scope)
        elif kind in {"import_statement", "import_alias"}:
            scope.names.update(imported_names(node))
            continue
        elif kind == "export_specifier":
            source = node.parent.parent if node.parent is not None else None
            name = node.child_by_field_name("name")
            if name is not None and (
                source is None or source.child_by_field_name("source") is None
            ):
                used.append((_text(name), scope))
            continue
        elif kind in _NAMES and not _is_name_of(node):
            used.append((_text(node), scope))
        stack.extend((child, scope) for child in node.named_children if child.id not in skip)
    return {name for name, scope in used if not scope.knows(name)}


def _bind(pattern: Node | None, scope: _Scope) -> set[int]:
    """Give a scope the names of a pattern. Returns the nodes that are no use of a name."""
    if pattern is None:
        return set()
    bound: set[int] = set()
    stack = [pattern]
    while stack:
        node = stack.pop()
        if node.type in _PATTERNS:
            scope.names.add(_text(node))
            bound.add(node.id)
        elif node.type in {"assignment_pattern", "object_assignment_pattern"}:
            stack.extend(n for n in [node.child_by_field_name("left")] if n is not None)
        elif node.type == "pair_pattern":
            stack.extend(n for n in [node.child_by_field_name("value")] if n is not None)
        elif node.type in {"object_pattern", "array_pattern", "rest_pattern"}:
            stack.extend(node.named_children)
    return bound


def _is_name_of(node: Node) -> bool:
    """Whether it is the name of the declaration that it is in."""
    parent = node.parent
    return (
        parent is not None and parent.type in _NAMED and parent.child_by_field_name("name") == node
    )


def imported_names(node: Node) -> Iterator[str]:
    """What an `import` makes known in its file."""
    stack = list(node.named_children)
    while stack:
        inner = stack.pop()
        if inner.type == "import_specifier":
            name = inner.child_by_field_name("alias") or inner.child_by_field_name("name")
            if name is not None:
                yield _text(name)
        elif inner.type == "identifier":
            yield _text(inner)
        else:
            stack.extend(inner.named_children)


def _text(node: Node) -> str:
    return (node.text or b"").decode(errors="replace")
