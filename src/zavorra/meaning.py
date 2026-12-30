"""What a piece of Python does when it runs, whatever it looks like.

Two sources with the same meaning differ only in layout, comments, docstrings and type
annotations: no test could tell them apart, so a change between them is not judged.
"""

from __future__ import annotations

import ast
import contextlib
import copy
from collections import Counter
from collections.abc import Iterable, Iterator

Definition = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
_LOGGERS = {"log", "logger", "logging"}
_FOR_IMPORTERS = {"__all__", "__version__", "__slots__", "__lazy_modules__"}
_TYPE_VARIABLES = {"TypeVar", "ParamSpec", "TypeVarTuple", "NewType"}


def is_docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _last_name(node: ast.expr) -> str:
    if isinstance(node, (ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def is_beyond_tests(node: ast.stmt) -> bool:
    """Statements that are there for people, type checkers or importers, not for a test."""
    match node:
        case ast.Pass() | ast.Assert() | ast.Global() | ast.Nonlocal() | ast.TypeAlias():
            return True
        case ast.Expr(value=ast.Constant()):
            return True
        case ast.Expr(value=ast.Call(func=ast.Attribute(value=owner, attr=method))):
            return method in _LOG_METHODS and _last_name(owner).lower().strip("_") in _LOGGERS
        case ast.If(test=ast.Compare(left=ast.Name(id="__name__"))):
            return True
        case ast.If(test=test):
            return _last_name(test) == "TYPE_CHECKING"
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            return any(_last_name(d) in {"overload", "abstractmethod"} for d in node.decorator_list)
        case ast.ClassDef(bases=bases):
            return any(_last_name(base) == "Protocol" for base in bases)
        case ast.AnnAssign(value=value, annotation=annotation):
            return value is None or _last_name(annotation) == "TypeAlias"
        case ast.Assign(targets=targets, value=value):
            names = {t.id for t in targets if isinstance(t, ast.Name)}
            if names & _FOR_IMPORTERS:
                return True
            return _last_name(value) in _TYPE_VARIABLES | {"getLogger"}
        case ast.ImportFrom(module="__future__"):
            return True
    return False


class _Strip(ast.NodeTransformer):
    def generic_visit(self, node: ast.AST) -> ast.AST:
        for name, value in ast.iter_fields(node):
            if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
                setattr(node, name, [s for s in value if not is_beyond_tests(s)])
        return super().generic_visit(node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        node.annotation = None
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.returns = None
        node.type_params = []
        return self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        node.returns = None
        node.type_params = []
        return self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        assert node.value is not None  # the others are beyond tests
        return self.generic_visit(ast.Assign([node.target], node.value))

    def visit_Call(self, node: ast.Call) -> ast.AST:
        if _last_name(node.func) == "cast" and len(node.args) == 2 and not node.keywords:
            return self.visit(node.args[1])  # type: ignore[no-any-return]
        return self.generic_visit(node)


def meaning(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    """What a definition does, under any name."""
    node = copy.deepcopy(node)
    node.name = ""
    return ast.dump(_Strip().visit(node))


def meaning_of(source: str) -> str | None:
    try:
        return ast.dump(_Strip().visit(ast.parse(source)))
    except (SyntaxError, ValueError):
        return None


def definitions(
    body: Iterable[ast.AST], prefix: str = ""
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]]:
    """Every function and class with its qualified name."""
    for node in body:
        if isinstance(node, Definition):
            yield prefix + node.name, node
            yield from definitions(node.body, f"{prefix}{node.name}.")
        else:
            yield from definitions(ast.iter_child_nodes(node), prefix)


def header_meaning(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    """The meaning of a definition's name, arguments, bases and decorators."""
    header = copy.copy(node)
    header.body = []
    return "header " + meaning(header)


def definitions_in(source: str) -> dict[str, set[str]]:
    """The qualified names in a source, each with what it and its header mean."""
    found: dict[str, set[str]] = {}
    with contextlib.suppress(SyntaxError, ValueError):
        for name, node in definitions(ast.parse(source).body):
            found.setdefault(name, set()).update((meaning(node), header_meaning(node)))
    return found


def moved(before: Iterable[str], after: Iterable[str]) -> set[str]:
    """The definitions that are somewhere else or have another name now, but no more copies."""
    old, new = _count(before), _count(after)
    return {means for means, copies in old.items() if new[means] <= copies}


def _count(sources: Iterable[str]) -> Counter[str]:
    found: Counter[str] = Counter()
    for source in sources:
        with contextlib.suppress(SyntaxError, ValueError):
            found.update(meaning(node) for _, node in definitions(ast.parse(source).body))
    return found
