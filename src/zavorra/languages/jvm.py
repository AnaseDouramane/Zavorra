"""Java, with Maven or Gradle."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from tree_sitter import Node

from zavorra.languages.code import CodePieces, walk
from zavorra.languages.grammar import JAVA
from zavorra.languages.grammar import words_of as _set
from zavorra.languages.javac import Direct, by_module
from zavorra.languages.toolchain import (
    MANY_SWITCHES,
    Around,
    Case,
    Check,
    Toolchain,
    highest,
    insert,
    junit,
    lenient,
    matches,
    same,
)  # fmt: skip
from zavorra.mentions import files_with

_ERRORS = r"^(?:\[ERROR\]\s+)?(\S+?\.java):\[?\d+(?:,\d+\])?:? (.*)$"
_METHODS = _set("method_declaration constructor_declaration compact_constructor_declaration")
_FIELDS = _set("field_declaration constant_declaration")
_TYPES = _set("class_declaration enum_declaration interface_declaration record_declaration")
_UNSEEN = _set("import_declaration line_comment block_comment static_initializer")
_STRICT = [  # what makes an error of a warning
    (r"(<(failOnWarnings?)>\s*)(?i:true)", r"\1false"),
    (r"<(arg|compilerArg)>\s*-Werror\s*</\1>", ""),
    (r"""(['"])-Werror\1""", r"\1-Xlint:none\1"),
]
_QUIET = [  # tools that look at the style, or that only slow the tests down
    "-Dcheckstyle.skip", "-Dspotbugs.skip", "-Dpmd.skip", "-Dcpd.skip", "-Drat.skip",
    "-Djacoco.skip", "-Dlicense.skip", "-Dspotless.check.skip", "-Dspotless.apply.skip",
    "-Dmaven.javadoc.skip", "-Dmaven.source.skip", "-Dgpg.skip", "-Danimal.sniffer.skip",
    "-Dfmt.skip", "-Dformatter.skip", "-Dimpsort.skip", "-Dsort.skip", "-Dbasepom.check.skip-all",
]  # fmt: skip
_HELPER = """package {package};

public final class P {{
  private static final boolean[] OFF = off();
  private static final String FOLDER = System.getenv("ZAVORRA_HITS");
  private static final java.util.concurrent.atomic.AtomicIntegerArray COUNT =
      new java.util.concurrent.atomic.AtomicIntegerArray({total});
  private static final java.util.concurrent.atomic.AtomicLongArray LAST =
      new java.util.concurrent.atomic.AtomicLongArray({total});
  private static final java.util.Map<String, String> TOLD =
      new java.util.concurrent.ConcurrentHashMap<String, String>();
  private static final java.util.Map<String, Boolean> OURS =
      new java.util.concurrent.ConcurrentHashMap<String, Boolean>();
  private static final java.util.concurrent.atomic.AtomicLong SPENT =
      new java.util.concurrent.atomic.AtomicLong();
  private static final long START = System.nanoTime();
  private static java.io.FileWriter file;

  private P() {{}}

  private static boolean[] off() {{
    String said = System.getenv("ZAVORRA_OFF");
    boolean[] off = new boolean[{switches}];
    for (String number : said == null || said.isEmpty() ? new String[0] : said.split(",")) {{
      off[Integer.parseInt(number)] = true;
    }}
    return off;
  }}

  public static boolean on(int n) {{
    return !OFF[n];
  }}

  public static void h(int n) {{
    if (FOLDER == null) {{
      return;
    }}
    int count = COUNT.incrementAndGet(n);
    long now = System.nanoTime();
    if (count > 100 || count < 0) {{
      // Who calls is slow to tell: not more than a fifth of the time goes there.
      boolean busy = SPENT.get() > 1000000000L + (now - START) / 5;
      if (now - LAST.get(n) < (busy ? 100000000L : 1000000L)) {{
        return;
      }}
    }}
    LAST.set(n, now);
    String line = n + "\\t" + test() + "\\n";
    if (TOLD.put(line, "") == null) {{
      write(line);
    }}
    SPENT.addAndGet(System.nanoTime() - now);
  }}

  private static boolean isOurs(String name) {{
    Boolean known = OURS.get(name);
    if (known == null) {{
      known = !name.matches("(java|javax|jdk|sun|com\\\\.sun|junit|org\\\\.(junit|testng|gradle)"
          + "|org\\\\.apache\\\\.maven|worker\\\\.org|org\\\\.spockframework)\\\\..*");
      OURS.put(name, known);
    }}
    return known;
  }}

  private static String test() {{
    StackTraceElement[] stack = new Throwable().getStackTrace();
    for (int i = stack.length - 1; i >= 0; i--) {{
      String name = stack[i].getClassName();
      if (isOurs(name)) {{
        int inner = name.indexOf('$');
        return inner < 0 ? name : name.substring(0, inner);
      }}
    }}
    return "";
  }}

  private static synchronized void write(String line) {{
    try {{
      if (file == null) {{
        java.io.File place = new java.io.File(FOLDER);
        file = new java.io.FileWriter(java.io.File.createTempFile("java", "", place));
      }}
      file.write(line);
      file.flush();
    }} catch (java.io.IOException e) {{
      return;
    }}
  }}
}}
"""


# Despite its name, with it only the files that have changed are compiled, and not the module.
_MAVEN = [*_QUIET, "-Dmaven.compiler.useIncrementalCompilation=false"]


@dataclass(eq=False)
class JavaTool(Toolchain):
    compiles: bool = True
    total: int = 0  # probes
    modules: dict[str, str] = field(default_factory=dict)  # test class -> its module
    reports: str = ""
    unbuilt: str = r"COMPILATION ERROR|Compilation failed|task '\S*:compile\w*'"

    def before(self, place: Path) -> None:
        for path in self.where(place).glob(self.reports):
            path.unlink(missing_ok=True)

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = []
        here = self.where(place)
        above = self.reports.count("/") - 1  # from the folder of a report to its module
        for path in sorted(here.glob(self.reports)):
            module = path.relative_to(here).parents[above].as_posix()
            for case, status, seconds in junit([path]):
                listed = (case.get("classname") or "").strip()
                # The report has the name of what ran, which can be a suite of other classes.
                name = path.stem.removeprefix("TEST-").split("$")[0]
                if not re.fullmatch(r"[\w.]+", name):  # JUnit 5 can show another name
                    name = listed.split("$")[0]
                self.modules.setdefault(name, module)
                self.heard(name, module, path, place, seconds)
                nested = listed.removeprefix(name).lstrip("$")
                test = f"{nested}.{case.get('name')}" if nested else str(case.get("name"))
                cases.append(Case(name, test, status, seconds))
        return cases

    def heard(self, name: str, module: str, report: Path, place: Path, seconds: float) -> None:
        """A test of this class took so long."""

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is JAVA and _source_root(parts) is not None

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        self.total = max(self.total, first + len(parts.probes))
        call = f"{_package(parts, self.directory)}.P.h"
        texts = {(p.line, p.column): f"{call}({first + n});" for n, p in enumerate(parts.probes)}
        return insert(parts.file.source, around(texts))

    def asks(self, parts: CodePieces) -> str:
        return f"({_package(parts, self.directory)}.P.on(%d))"

    def helpers(self, files: Iterable[CodePieces]) -> dict[Path, str]:
        found = {}
        for parts in files:
            root, name = _source_root(parts), _package(parts, self.directory)
            assert root is not None
            found[root / name / "P.java"] = _HELPER.format(
                package=name, total=self.total, switches=MANY_SWITCHES
            )
        names = ("pom.xml", "build.gradle", "build.gradle.kts")
        return found | lenient(list(found), self.root, names, _STRICT)


@dataclass(eq=False)
class Maven(JavaTool):
    reports: str = "**/target/surefire-reports/TEST-*.xml"
    program: str = "mvn"
    many: bool = False  # more than one module
    offline: bool = False  # everything was downloaded before
    shapes: dict[Path, Shape | None] = field(default_factory=dict)  # of the files in the copies
    direct: Direct = field(default_factory=Direct)

    def clean(self, place: Path, written: Iterable[Path], whole: bool) -> None:
        """Only the files that are newer than their classes are compiled (see `_MAVEN`).

        So those that have the name of something that has changed have to look newer. This does not
        find all that can go wrong in other files, and the last run compiles everything.
        """
        fresh = whole or (place not in self.shapes and not self.seeds)
        whole = fresh
        self.shapes[place] = None
        names: set[str] = set()
        for path in written:
            here = place / path.relative_to(self.root)
            self.direct.changed(place, [path.relative_to(self.root)])
            before, now = self.shapes.get(here) or shape(path), shape(here)
            self.shapes[here] = now
            whole = whole or before.rest != now.rest
            names.update(name for some, _ in before.members ^ now.members for name in some)
        if names and not whole:
            for name in files_with(self.root, names, ["*.java"]):
                self.direct.changed(place, [Path(name)])
                with contextlib.suppress(OSError):
                    os.utime(place / name)
        if whole:
            self.direct.stale[place] = None
            for pom in self.where(place).rglob("pom.xml"):
                for name in ("classes", "test-classes", "maven-status"):
                    folder = pom.parent / "target" / name
                    if fresh:
                        shutil.rmtree(folder, ignore_errors=True)
                    for path in folder.rglob("*.class"):  # the rest is not from the compiler
                        path.unlink(missing_ok=True)

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        command = [self.program, "-B", "-ntp", *(["-o"] if self.offline else []), *_MAVEN]
        if units is None and not self.offline:
            command.append("-X")  # once, to know how it does what it does
        if units is not None:
            modules = sorted({self.modules.get(unit, ".") for unit in units})
            if self.many and modules != ["."]:
                command += ["-pl", ",".join(modules), "-am"]
            command += [
                f"-Dtest={','.join(units)}", "-DfailIfNoTests=false",
                "-Dsurefire.failIfNoSpecifiedTests=false",
            ]  # fmt: skip
        fail = (
            ["-Dsurefire.skipAfterFailureCount=1"]
            if stop
            else ["-fae", "-Dmaven.test.failure.ignore"]
        )
        return [[*command, *fail, *self.args, "test"]]

    def ending(self, seconds: int) -> list[str]:
        return [f"-Dsurefire.timeout={seconds}"]

    def quickly(self, place: Path, command: Sequence[str]) -> list[str]:
        return [part for part in command if part != "-X"]

    def implies(self, check: Check, quick: bool) -> bool:
        return check.implied or (quick and self.direct.works and not self.direct.slow)

    def hear(self, place: Path, command: Sequence[str], log: str, fine: bool) -> str:
        return self.direct.hear(log, place, self.where(place)) if "-X" in command else log

    def heard(self, name: str, module: str, report: Path, place: Path, seconds: float) -> None:
        if not self.direct.works:
            self.direct.read_report(module, report, place)
            self.direct.seconds[name] = self.direct.seconds.get(name, 0.0) + seconds

    def folder(self, place: Path, command: Sequence[str]) -> Path:
        here = next((part for part in command if part.startswith("-Dbasedir=")), "")
        return Path(here.partition("=")[2]) if here else super().folder(place, command)

    def get_ready(self, place: Path, folder: Path) -> bool:
        if not self.direct.is_known or not self.direct.get_ready(place, folder / "direct"):
            return False
        self.direct.works = True
        self.direct.stale[place] = None  # so that it compiles everything once
        self.shapes.pop(place, None)  # and Maven too, if it has to go on without this
        return self.direct.build(place, forgiving=True) is not None

    def agrees(self, expected: Mapping[str, Set[str]], found: Mapping[str, Set[str]]) -> bool:
        self.direct.compare(expected, found)
        self.hurries = self.builds_fast = self.direct.works
        if self.direct.works:
            modules = {Path(out).parent for out in self.direct.compiles}
            here = Path("{here}", self.directory.relative_to(self.root))
            self.seeds = tuple(sorted(
                path.relative_to(here).as_posix() for path in modules if path.is_relative_to(here)
            ))  # fmt: skip
        return self.direct.works

    def build(self, place: Path) -> str | None:
        return self.direct.build(place) if self.direct.works else None

    def directly(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool,
        first: Sequence[tuple[str, str]],
    ) -> list[list[str]] | None:  # fmt: skip
        modules = by_module(self.modules if units is None else units, self.modules)
        return self.direct.commands(place, self.where(place), report, modules, stop, first)

    def end(self) -> None:
        self.direct.close()

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = super().read(place, report, log)
        self.offline = self.offline or bool(cases)
        if cases and not self.many:  # with more modules, some may not be compiled
            self.direct.stale[place] = set()
        return cases


@dataclass(eq=False)
class Gradle(JavaTool):
    reports: str = "**/build/test-results/test/TEST-*.xml"
    program: list[str] = field(default_factory=list)

    def environment(self) -> dict[str, str]:
        # A daemon of its own, which goes away soon.
        return {"GRADLE_OPTS": "$OLD -Dorg.gradle.daemon.idletimeout=60000"}

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        command = [*self.program, "-q", "--console=plain", f"--max-workers={workers}"]
        command += ["--fail-fast"] if stop and units is not None else ["--continue"]
        if units is None:
            return [[*command, *self.args, "test"]]
        tasks: list[str] = []
        for module in sorted({self.modules.get(unit, ".") for unit in units}):
            tasks.append("test" if module == "." else f":{module.replace('/', ':')}:test")
            for unit in units:
                if self.modules.get(unit, ".") == module:
                    tasks += ["--tests", unit]
        if stop:  # an option of the task, not of the program
            command.remove("--fail-fast")
            tasks.append("--fail-fast")
        return [[*command, *self.args, *tasks]]


class Shape(NamedTuple):
    """What other files can see of one."""

    members: frozenset[tuple[frozenset[str], str]]  # their names, and all but their bodies
    rest: str  # the types, mostly


def shape(path: Path) -> Shape:
    try:
        source = path.read_bytes()
    except OSError:
        return Shape(frozenset(), "")
    if path.suffix != ".java":
        return Shape(frozenset(), source.decode(errors="replace"))
    root = JAVA.parse(source.decode(errors="replace"), ".java")
    members = set()
    left, end = [], 0
    for node in walk(root):
        if node.start_byte < end:
            continue
        said = {word for c in node.children if c.type == "modifiers" for word in _said(c).split()}
        body = node.child_by_field_name("body")
        if node.type in _METHODS | _FIELDS and not (body is None and node.type in _METHODS):
            if "private" not in said:
                last = body.start_byte if body is not None else node.end_byte
                text = source[node.start_byte : last].decode(errors="replace")
                members.add((frozenset(_names(node)), " ".join(text.split())))
        elif node.type not in _UNSEEN and not (node.type in _TYPES and "private" in said):
            continue
        left.append(source[end : node.start_byte])
        end = node.end_byte
    text = b" ".join([*left, source[end:]]).decode(errors="replace")
    return Shape(frozenset(members), " ".join(text.split()))


def _names(node: Node) -> list[str]:
    named = node.children_by_field_name("declarator") or [node]
    return [_said(each.child_by_field_name("name")) for each in named]


def _said(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""


def _source_root(parts: CodePieces) -> Path | None:
    """The folder that the packages of a file begin in."""
    found = re.search(r"^\s*package\s+([\w.]+)\s*;", parts.file.source, re.MULTILINE)
    folder = parts.file.path.parent
    for name in reversed(found[1].split(".") if found else []):
        if folder.name != name:
            return None
        folder = folder.parent
    return folder


def _package(parts: CodePieces, directory: Path) -> str:
    """One for each source folder: two modules cannot have the same package."""
    root = _source_root(parts)
    assert root is not None
    return "zv_" + re.sub(r"\W+", "_", root.relative_to(directory).as_posix()).strip("_").lower()


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    found: dict[Path, Toolchain] = {}
    for path in files:
        if (top := highest(path, root, "pom.xml")) is not None:
            found.setdefault(top, _maven(root, top, list(args)))
            continue
        top = highest(path, root, "settings.gradle", "settings.gradle.kts") or highest(
            path, root, "build.gradle", "build.gradle.kts"
        )
        if top is not None:
            found.setdefault(top, _gradle(root, top, list(args)))
    return list(found.values())


def _maven(root: Path, folder: Path, args: list[str]) -> Maven:
    wrapper = "mvnw.cmd" if os.name == "nt" else "./mvnw"
    program = "mvn" if shutil.which("mvn") or not (folder / wrapper).exists() else wrapper
    many = matches(r"<modules>", folder / "pom.xml")
    command = (program, "-B", "-ntp", "-X", *_MAVEN, *args, "-fae", "test-compile")
    # The tests compile their module and what it needs: this is for the modules that need it.
    check = Check("mvn test-compile", command, not many, _ERRORS, implied=not many)
    return Maven(
        root, folder, args, name="mvn test", program=program, many=many, checks=[[check]],
    )  # fmt: skip


def _gradle(root: Path, folder: Path, args: list[str]) -> Gradle:
    wrapper = "gradlew.bat" if os.name == "nt" else "gradlew"
    program = ["gradle"]
    if (folder / wrapper).exists():
        program = [f".\\{wrapper}"] if os.name == "nt" else ["sh", wrapper]
    command = (*program, "-q", "--console=plain", "--continue", *args, "testClasses")
    return Gradle(
        root, folder, args, name="gradle test", program=program,
        checks=[[Check("gradle testClasses", command, True, _ERRORS)]],
    )  # fmt: skip
