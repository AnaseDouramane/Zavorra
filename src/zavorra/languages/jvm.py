"""Java, with Maven or Gradle."""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import JAVA
from zavorra.languages.toolchain import (
    Case,
    Check,
    Toolchain,
    highest,
    insert,
    junit,
    matches,
    nearest,
)  # fmt: skip

_ERRORS = r"^(?:\[ERROR\]\s+)?(\S+?\.java):\[?\d+(?:,\d+\])?:? (.*)$"
_QUIET = [  # tools that look at the style, or that only slow the tests down
    "-Dcheckstyle.skip", "-Dspotbugs.skip", "-Dpmd.skip", "-Dcpd.skip", "-Drat.skip",
    "-Djacoco.skip", "-Dlicense.skip", "-Dspotless.check.skip", "-Dspotless.apply.skip",
    "-Dmaven.javadoc.skip", "-Dmaven.source.skip", "-Dgpg.skip", "-Danimal.sniffer.skip",
    "-Dfmt.skip", "-Dformatter.skip", "-Dimpsort.skip", "-Dsort.skip", "-Dbasepom.check.skip-all",
]  # fmt: skip
_HELPER = """package {package};

public final class P {{
  private static final java.util.concurrent.atomic.AtomicIntegerArray COUNT =
      new java.util.concurrent.atomic.AtomicIntegerArray({total});
  private static final java.util.concurrent.atomic.AtomicLongArray LAST =
      new java.util.concurrent.atomic.AtomicLongArray({total});
  private static final java.util.Map<String, String> TOLD =
      new java.util.concurrent.ConcurrentHashMap<String, String>();
  private static java.io.FileWriter file;

  private P() {{}}

  public static void h(int n) {{
    int count = COUNT.incrementAndGet(n);
    long now = System.nanoTime();
    if (count > 100 && now - LAST.get(n) < 1000000L) {{
      return;
    }}
    LAST.set(n, now);
    String line = n + "\\t" + test() + "\\n";
    if (TOLD.put(line, "") == null) {{
      write(line);
    }}
  }}

  private static String test() {{
    StackTraceElement[] stack = new Throwable().getStackTrace();
    for (int i = stack.length - 1; i >= 0; i--) {{
      String name = stack[i].getClassName();
      if (!name.matches("(java|javax|jdk|sun|com\\\\.sun|junit|org\\\\.(junit|testng|gradle)"
          + "|org\\\\.apache\\\\.maven|worker\\\\.org|org\\\\.spockframework)\\\\..*")) {{
        int inner = name.indexOf('$');
        return inner < 0 ? name : name.substring(0, inner);
      }}
    }}
    return "";
  }}

  private static synchronized void write(String line) {{
    String folder = System.getenv("ZAVORRA_HITS");
    if (folder == null) {{
      return;
    }}
    try {{
      if (file == null) {{
        java.io.File place = new java.io.File(folder);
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


@dataclass(eq=False)
class JavaTool(Toolchain):
    total: int = 0  # probes
    modules: dict[str, str] = field(default_factory=dict)  # test class -> its module
    reports: str = ""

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
                name = (case.get("classname") or path.stem.removeprefix("TEST-")).split("$")[0]
                name = name.strip()
                if not re.fullmatch(r"[\w.]+", name):  # JUnit 5 can show another name
                    name = path.stem.removeprefix("TEST-").split("$")[0]
                self.modules.setdefault(name, module)
                nested = (case.get("classname") or "").partition("$")[2]
                test = f"{nested}.{case.get('name')}" if nested else str(case.get("name"))
                cases.append(Case(name, test, status, seconds))
        return cases

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is JAVA and _source_root(parts) is not None

    def instrument(self, parts: CodePieces, first: int) -> str:
        self.total = max(self.total, first + len(parts.probes))
        call = f"{_package(parts, self.directory)}.P.h"
        texts = {(p.line, p.column): f"{call}({first + n});" for n, p in enumerate(parts.probes)}
        return insert(parts.file.source, texts)

    def helpers(self, files: Iterable[CodePieces]) -> dict[Path, str]:
        found = {}
        for parts in files:
            root, name = _source_root(parts), _package(parts, self.directory)
            assert root is not None
            found[root / name / "P.java"] = _HELPER.format(package=name, total=self.total)
        return found


@dataclass(eq=False)
class Maven(JavaTool):
    reports: str = "**/target/surefire-reports/TEST-*.xml"
    program: str = "mvn"
    many: bool = False  # more than one module
    offline: bool = False  # everything was downloaded before

    def clean(self, place: Path, written: Iterable[Path]) -> None:
        """A class that is gone from the code would still be there, compiled."""
        for path in written:
            module = nearest(path, self.root, "pom.xml")
            if module is not None and path.suffix == ".java":
                target = place / module.relative_to(self.root) / "target"
                for name in ("classes", "test-classes", "maven-status"):
                    shutil.rmtree(target / name, ignore_errors=True)

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        command = [self.program, "-B", "-ntp", *(["-o"] if self.offline else []), *_QUIET]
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

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = super().read(place, report, log)
        self.offline = self.offline or bool(cases)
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
    command = (program, "-B", "-ntp", "-q", *_QUIET, *args, "test-compile")
    check = Check("mvn test-compile", command, True, _ERRORS, implied=not many)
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
