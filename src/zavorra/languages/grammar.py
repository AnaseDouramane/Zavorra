"""What Zavorra has to know about the syntax of each language that is not Python."""

from __future__ import annotations

import importlib
import re
import threading
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tree_sitter

_LOGGERS = r"(?:this\.|self\.|@)?_*(?:log|logger|logging|slog|LOG|LOGGER|Log|Logger)"
_LEVELS = r"(?i:trace|debug|info|information|warn|warning|error|critical|fatal|log|print|verbose)"


@dataclass(frozen=True, eq=False)
class Language:
    name: str
    suffixes: tuple[str, ...]
    grammar: tuple[str, str]  # a module of tree-sitter, and the function that gives it
    test_files: str  # a regular expression for their paths
    containers: frozenset[str]  # what holds statements or members that can go one by one
    functions: frozenset[str]
    branches: frozenset[str] = frozenset()  # the cases of a `switch`
    clauses: frozenset[str] = frozenset({"else_clause", "catch_clause", "finally_clause"})
    ifs: frozenset[str] = frozenset({"if_statement"})
    tries: frozenset[str] = frozenset({"try_statement"})
    labels: frozenset[str] = frozenset()  # children of a container that are not statements
    # What no test can see: there for people, for a type checker or for who imports the file.
    ignored: frozenset[str] = frozenset()
    ignored_text: str = r"(?!)"
    imports: frozenset[str] = frozenset()  # those that only the compiler needs
    attributes: frozenset[str] = frozenset()  # they belong to what comes after them
    spaces: frozenset[str] = frozenset()  # they only hold the rest, such as a namespace
    comment: str = r"//|/\*|\*(\s|/|$)"  # how a line that is only a comment begins
    compiled: bool = False  # what is not there any more is an error before any test runs
    grammars: dict[str, tuple[str, str]] = field(default_factory=dict)  # for some suffixes

    def is_test_file(self, name: str) -> bool:
        return re.search(self.test_files, name) is not None

    def parse(self, source: str, suffix: str) -> tree_sitter.Node:
        module, function = self.grammars.get(suffix, self.grammar)
        return _parser(module, function).parse(source.encode()).root_node


class _Parsers(threading.local):
    """A parser for each language and thread: two threads cannot use the same."""

    def __init__(self) -> None:
        self.made: dict[tuple[str, str], tree_sitter.Parser] = {}


_parsers = _Parsers()


def _parser(module: str, function: str) -> tree_sitter.Parser:
    if (module, function) not in _parsers.made:
        import tree_sitter

        language = tree_sitter.Language(getattr(importlib.import_module(module), function)())
        _parsers.made[module, function] = tree_sitter.Parser(language)
    return _parsers.made[module, function]


def words_of(text: str) -> frozenset[str]:
    return frozenset(text.split())


_set = words_of

_WEB_TESTS = (
    r"(^|/)(__tests__|__mocks__|__fixtures__|tests?|specs?|e2e|cypress|fixtures|testing)/"
    r"|\.(test|spec|e2e|stories|bench|cy|test-d)\.[cm]?[jt]sx?$"
    r"|(^|/)(test|tests|spec)\.[cm]?[jt]sx?$"
    r"|\.(config|conf|setup)\.[cm]?[jt]s$|(^|/)\.[^/]*\.[cm]?js$|(^|/)(gulpfile|Gruntfile)\."
    r"|\.d\.[cm]?ts$|\.min\.js$"
)
_WEB_CONTAINERS = _set("program statement_block class_body switch_case switch_default")
_WEB_FUNCTIONS = _set(
    "function_declaration function_expression generator_function_declaration generator_function "
    "arrow_function method_definition"
)
_WEB_IGNORED = (
    rf"""^(['"]use \w+['"];?$|{_LOGGERS}\.{_LEVELS}\(|console\.assert\("""
    r"|(module\.)?exports\s*=|export\s*(type\s*)?(\*|\{)|import\s+type\b)"
)

JAVASCRIPT = Language(
    name="JavaScript",
    suffixes=(".js", ".mjs", ".cjs", ".jsx"),
    grammar=("tree_sitter_javascript", "language"),
    test_files=_WEB_TESTS,
    containers=_WEB_CONTAINERS,
    functions=_WEB_FUNCTIONS,
    branches=_set("switch_case switch_default"),
    ignored=_set("empty_statement debugger_statement hash_bang_line"),
    ignored_text=_WEB_IGNORED,
    attributes=_set("decorator"),
)

TYPESCRIPT = Language(
    name="TypeScript",
    suffixes=(".ts", ".tsx", ".mts", ".cts"),
    grammar=("tree_sitter_typescript", "language_typescript"),
    grammars={".tsx": ("tree_sitter_typescript", "language_tsx")},
    test_files=_WEB_TESTS,
    containers=_WEB_CONTAINERS,
    functions=_WEB_FUNCTIONS,
    branches=_set("switch_case switch_default"),
    ignored=_set(
        "empty_statement debugger_statement interface_declaration type_alias_declaration "
        "ambient_declaration function_signature method_signature abstract_method_signature "
        "index_signature property_signature"
    ),
    ignored_text=_WEB_IGNORED + r"|^export\s+(declare|interface|type|abstract\s+interface)\b",
    attributes=_set("decorator"),
)

GO = Language(
    name="Go",
    suffixes=(".go",),
    grammar=("tree_sitter_go", "language"),
    test_files=r"_test\.go$|(^|/)(testdata|vendor|examples?|third_party)/|\.pb\.go$",
    containers=_set(
        "source_file statement_list const_declaration var_spec_list field_declaration_list"
    ),
    functions=_set("function_declaration method_declaration func_literal"),
    branches=_set("expression_case type_case communication_case default_case"),
    ignored=_set("package_clause empty_statement"),
    ignored_text=rf"^({_LOGGERS}\.{_LEVELS}\w*\(|var\s+_\s|func\s+main\(\))",
    imports=_set("import_declaration"),
    compiled=True,
)

RUST = Language(
    name="Rust",
    suffixes=(".rs",),
    grammar=("tree_sitter_rust", "language"),
    test_files=r"(^|/)(tests|benches|examples|fuzz)/|(^|/)(build|tests?)\.rs$|_tests?\.rs$",
    containers=_set("source_file block declaration_list field_declaration_list"),
    functions=_set("function_item closure_expression"),
    branches=_set("match_arm"),
    ifs=_set("if_expression"),
    ignored=_set(
        "extern_crate_declaration inner_attribute_item empty_statement function_signature_item "
        "associated_type type_item macro_definition"
    ),
    ignored_text=(
        r"^((log|tracing)::)?(trace|debug|info|warn|error|(debug_)?assert(_eq|_ne)?)!"
        r"|^(pub(\([^)]*\))?\s+)?mod\s+\w+;|^(async\s+)?fn\s+main\(\)"
    ),
    imports=_set("use_declaration"),
    attributes=_set("attribute_item"),
    compiled=True,
)

JAVA = Language(
    name="Java",
    suffixes=(".java",),
    grammar=("tree_sitter_java", "language"),
    test_files=r"(^|/)(src/(test|it|integrationTest|testFixtures|jmh)|tests?)/"
    r"|(Tests?|TestCase|IT)\.java$|(^|/)(module|package)-info\.java$",
    containers=_set(
        "program class_body interface_body enum_body_declarations annotation_type_body block "
        "constructor_body switch_block_statement_group"
    ),
    functions=_set(
        "method_declaration constructor_declaration compact_constructor_declaration "
        "lambda_expression static_initializer"
    ),
    branches=_set("switch_block_statement_group switch_rule"),
    tries=_set("try_statement try_with_resources_statement"),
    labels=_set("switch_label"),
    ignored=_set("package_declaration assert_statement explicit_constructor_invocation"),
    ignored_text=(
        rf"^({_LOGGERS}\.{_LEVELS}\(|private\s+static\s+final\s+long\s+serialVersionUID\b"
        r"|public\s+static\s+void\s+main\(|(private|protected|public)?\s*(static\s+)?(final\s+)?"
        r"(static\s+)?\w*Logger\s)"
    ),
    imports=_set("import_declaration"),
    compiled=True,
)

CSHARP = Language(
    name="C#",
    suffixes=(".cs",),
    grammar=("tree_sitter_c_sharp", "language"),
    test_files=r"(^|/)[^/]*(Tests?|Specs?|Benchmarks?)/|(^|/)(tests?|samples|bin|obj)/"
    r"|(Tests?|Specs?|TestBase|AssemblyInfo)\.cs$|\.(g|Designer|generated)\.cs$",
    containers=_set(
        "compilation_unit declaration_list block switch_section file_scoped_namespace_declaration"
    ),
    functions=_set(
        "method_declaration constructor_declaration local_function_statement lambda_expression "
        "anonymous_method_expression accessor_declaration operator_declaration "
        "destructor_declaration"
    ),
    branches=_set("switch_section switch_expression_arm"),
    spaces=_set("file_scoped_namespace_declaration namespace_declaration"),
    ignored=_set("empty_statement global_attribute extern_alias_directive delegate_declaration"),
    ignored_text=rf"^({_LOGGERS}\.(Log)?{_LEVELS}\w*\(|"
    r"(System\.Diagnostics\.)?(Debug|Trace)\.\w+\(|(public\s+|private\s+|internal\s+)?static\s+"
    r"(async\s+)?(void|int|Task(<int>)?)\s+Main\()",
    imports=_set("using_directive"),
    compiled=True,
)

PHP = Language(
    name="PHP",
    suffixes=(".php",),
    grammar=("tree_sitter_php", "language_php"),
    test_files=r"(^|/)([Tt]ests?|vendor|stubs?|fixtures)/|Tests?\.php$|\.blade\.php$|(^|/)\.",
    containers=_set("program declaration_list compound_statement case_statement default_statement"),
    functions=_set("function_definition method_declaration anonymous_function arrow_function"),
    branches=_set("case_statement default_statement match_conditional_expression"),
    clauses=_set("else_clause else_if_clause catch_clause finally_clause"),
    ignored=_set(
        "php_tag text_interpolation text declare_statement namespace_definition empty_statement"
    ),
    ignored_text=r"^(assert\(|\$?(this->)?(log|logger)->\w+\(|Log::\w+\()",
    imports=_set("namespace_use_declaration"),
    comment=r"//|/\*|\*(\s|/|$)|#(?!\[)",
)

RUBY = Language(
    name="Ruby",
    suffixes=(".rb",),
    grammar=("tree_sitter_ruby", "language"),
    test_files=r"(^|/)(spec|tests?|features|vendor)/|_(spec|test)\.rb$|(^|/)(Rakefile|Gemfile)",
    containers=_set("program body_statement then else ensure block_body begin"),
    functions=_set("method singleton_method do_block block lambda"),
    branches=_set("when in_clause"),
    clauses=_set("else elsif rescue ensure"),
    ifs=_set("if unless"),
    tries=_set("begin body_statement"),
    ignored=_set("empty_statement"),
    ignored_text=rf"^((Rails\.)?{_LOGGERS}\.{_LEVELS}|(private|protected|public|module_function)$)",
    comment=r"#",
)

_NATIVE_TESTS = (
    r"(^|/)(tests?|testing|unittests?|bench(marks?)?|examples?|third_party|vendor|extern(al)?)/"
    r"|(^|/)(test_[^/]*|[^/]*_(unit)?tests?)\.\w+$|(^|/)test[^/]*\.\w+$"
)
_NATIVE_IGNORED = (
    r"^((static_)?assert|_Static_assert|Q_UNUSED|UNUSED|LOG(_\w+)?|SPDLOG_\w+)\s*\("
    r"|^(int|void|auto)\s+main\s*\(|^\(void\)\s*\w+;$|^extern\b"
)

C = Language(
    name="C",
    suffixes=(".c",),
    grammar=("tree_sitter_c", "language"),
    test_files=_NATIVE_TESTS,
    containers=_set("translation_unit compound_statement case_statement"),
    functions=_set("function_definition"),
    branches=_set("case_statement"),
    ignored=_set(
        "preproc_include preproc_def preproc_function_def preproc_call preproc_if preproc_ifdef "
        "linkage_specification empty_statement"
    ),
    ignored_text=_NATIVE_IGNORED,
    compiled=True,
)

CPP = Language(
    name="C++",
    suffixes=(".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h"),
    grammar=("tree_sitter_cpp", "language"),
    test_files=_NATIVE_TESTS,
    containers=_set(
        "translation_unit compound_statement case_statement declaration_list field_declaration_list"
    ),
    functions=_set("function_definition lambda_expression"),
    branches=_set("case_statement"),
    labels=_set("access_specifier"),
    spaces=_set("namespace_definition linkage_specification"),
    ignored=(C.ignored - _set("linkage_specification"))
    | _set("using_declaration alias_declaration static_assert_declaration friend_declaration"),
    ignored_text=_NATIVE_IGNORED,
    compiled=True,
)

LANGUAGES = (JAVASCRIPT, TYPESCRIPT, JAVA, CSHARP, GO, RUST, PHP, RUBY, C, CPP)
_BY_SUFFIX = {suffix: language for language in LANGUAGES for suffix in language.suffixes}


def language_of(name: str) -> Language | None:
    return _BY_SUFFIX.get(PurePosixPath(name).suffix)
