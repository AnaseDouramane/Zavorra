"""Java without Maven, for most tries: it takes seconds to start, and the tests often take less.

What Maven says of itself in its log tells how it compiles and how it runs the tests. With that a
compiler that stays there takes only the files that have changed, and the tests run in a Java of
their own. All this is for tries: the run at the end is Maven's.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import xml.etree.ElementTree as ElementTree
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from pathlib import Path

from zavorra.languages.live import Live
from zavorra.languages.toolchain import INJECT

_STEP = re.compile(r"^\[INFO\] --- (.*?) ---$", re.MULTILINE)
_OPTIONS = re.compile(r"^\[DEBUG\] Command line options:\s*\n\[DEBUG\] (-.*)$", re.MULTILINE)
_SETTING = re.compile(r"^\[DEBUG\]\s+\([sf]\) (\w+) = (.*)$", re.MULTILINE)
_SOURCE = re.compile(r"^\[DEBUG\] (/\S.*\.java|[A-Za-z]:\\.*\.java)$", re.MULTILINE)
_JVM = re.compile(r"^\[DEBUG\] Using JVM: (.*?)(?: with Java version.*)?$", re.MULTILINE)
_NOISE = re.compile(r"^(\[DEBUG\]|\s+at \S+ ?\(|\s+\.\.\. \d+ more|Caused by: org\.apache\.maven)")
# What every Java has, or what only Maven's plugin needs.
_OWN = re.compile(
    r"(java|javax|sun|os|user|file|path|line|jdk|native|stdout|stderr|surefire|awt)\b"
    r"|maven\.(home|conf|multiModule|compiler|test)|classworlds|library\.jansi|test$|env\."
    r"|\w+\.skip|http\.|https\."
)
# Only warnings, or errors that are not of the language. `-J` is for a compiler of its own.
_STYLE = re.compile(r"-Xplugin:ErrorProne|-Xep|-Werror$|-Xlint|-deprecation$|-J|-Xmaxwarns")
_SPLIT = "\x1f"
# The name of a test that is a method, maybe of a class inside, maybe for one of some values.
_METHOD = re.compile(r"((?:\w+(?:\$\w+)*\.)?)(\w+)(?:\(.*)?(?:\[.*)?", re.DOTALL)


@dataclass
class Compile:
    """A run of the compiler: of the code of a module, or of its tests."""

    options: list[str]
    sources: set[Path]  # from the repository


@dataclass
class Run:
    """How the tests of a module run."""

    java: str = ""
    options: list[str] = field(default_factory=list)
    classpath: list[str] = field(default_factory=list)
    main: str = ""
    works: bool = True  # whether all of it is known


@dataclass
class Direct:
    """What replaces Maven. `{here}` stands for the copy of the project."""

    compiles: dict[str, Compile] = field(default_factory=dict)  # by the folder they write in
    runs: dict[str, Run] = field(default_factory=dict)  # by module
    stale: dict[Path, set[Path] | None] = field(default_factory=dict)  # in a copy; None: all
    works: bool = False  # the tests ran without Maven just as with it
    slow: set[str] = field(default_factory=set)  # classes for which they did not
    seconds: dict[str, float] = field(default_factory=dict)  # of each class
    _live: Live | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _classes: Path | None = None  # of what runs the tests
    _from: Path | None = None  # the copy where Maven said it

    # What Maven says

    def hear(self, log: str, place: Path, where: Path) -> str:
        """Learn from a log with all the details. Returns it without them."""
        self._from = self._from or place  # more than one would say the same
        steps = list(_STEP.finditer(log)) if self._from == place else []
        ends = [*(step.start() for step in steps[1:]), len(log)]
        for step, end in zip(steps, ends, strict=False):
            said = log[step.end() : end]
            if re.search(r"compiler\S*:(test)?[cC]ompile\b", step[1]):
                self._hear_compile(said, place)
            elif re.search(r"surefire\S*:test\b", step[1]):
                self._hear_run(said, place, where)
        return "\n".join(line for line in log.split("\n") if not _NOISE.match(line))

    def _hear_compile(self, said: str, place: Path) -> None:
        if not (found := _OPTIONS.search(said)):
            return
        options: list[str] = []
        for part in re.split(r"\s+(?=-)", found[1].strip()):
            if _STYLE.match(part):
                continue
            name, _, value = part.partition(" ")
            options += [name, value.strip()] if value.strip() else [name]
        sources = {
            Path(path).relative_to(place)
            for path in _SOURCE.findall(said)
            if Path(path).is_relative_to(place)
        }
        if "-d" in options and sources and not any("@" in option for option in options):
            options = [self._general(option, place) for option in options]
            out = options[options.index("-d") + 1]
            if out in self.compiles and self.compiles[out].options != options:
                self.compiles[out].sources -= sources  # two that write in the same folder
                out += f" {len(self.compiles)}"
            self.compiles.setdefault(out, Compile(options, set())).sources |= sources

    def _hear_run(self, said: str, place: Path, where: Path) -> None:
        settings = dict(_SETTING.findall(said))
        java = _JVM.search(said)
        folder = Path(settings.get("basedir", ""))
        if java is None or not folder.is_relative_to(where):
            return
        run = self.runs.setdefault(folder.relative_to(where).as_posix(), Run())
        run.java = java[1].strip().strip('"')
        line = re.sub(r"@\{\w+\}|\$\{\w+\}", "", settings.get("argLine", ""))
        run.options = [self._general(part, place) for part in line.split()]
        working = Path(settings.get("workingDirectory", folder))
        others = ("environmentVariables", "groups", "excludedGroups", "suiteXmlFiles")
        run.works = working == folder and all(
            settings.get(name, "") in ("", "{}", "[]") for name in others
        )

    def read_report(self, module: str, path: Path, place: Path) -> None:
        """The class path and the settings that the tests of a module had."""
        run = self.runs.get(module)
        if run is None or run.classpath:
            return
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            return
        given = {p.get("name", ""): p.get("value", "") for p in root.iter("property")}
        text = given.get("surefire.test.class.path") or given.get("java.class.path", "")
        paths = [path for path in text.split(os.pathsep) if path]
        names = " ".join(Path(path).name for path in paths)
        if "junit-platform-engine" in names or "junit-jupiter-api" in names:
            run.main = "ZvJUnit5"
            paths += _launcher(paths)
            run.works = run.works and "junit-platform-launcher" in " ".join(paths)
        elif re.search(r"\bjunit(-dep)?-4\.", names) and "testng" not in names:
            run.main = "ZvJUnit4"
        else:
            run.works = False
        run.classpath = [self._general(path, place) for path in paths]
        run.options += [
            f"-D{name}={self._general(value, place)}"
            for name, value in given.items()
            if not _OWN.match(name)
        ]

    def _general(self, text: str, place: Path) -> str:
        return text.replace(str(place), "{here}")

    # Compiling

    @property
    def is_known(self) -> bool:
        runs = [run for run in self.runs.values() if run.classpath]
        return bool(self.compiles) and bool(runs) and all(run.works for run in runs)

    def changed(self, place: Path, paths: Iterable[Path]) -> None:
        """These files have to be compiled again, given from the repository."""
        if (stale := self.stale.setdefault(place, None)) is not None:
            stale.update(paths)

    def build(self, place: Path, forgiving: bool = False) -> str | None:
        """Compile what has changed in a copy. Returns what is wrong, or None if only Maven knows.

        What is wrong has to be in a file: anything else says nothing about the code. `forgiving`:
        forget the modules that do not compile, as Maven may have had to leave them out, too.
        """
        stale = self.stale.setdefault(place, None)
        for name, compile_ in tuple(self.compiles.items()):
            some = {path for path in compile_.sources if stale is None or path in stale}
            some = {path for path in some if (place / path).is_file()}
            options = [option.replace("{here}", str(place)) for option in compile_.options]
            out = Path(options[options.index("-d") + 1])
            for path in compile_.sources if stale is None else compile_.sources & stale:
                _remove_classes(out, place / path, options)
            if not some:
                continue
            files = [str(place / path) for path in sorted(some)]
            errors = self._compile([*options, "--", *files])
            if errors is None or (errors and ".java:[" not in "".join(errors)):
                self.works = False
                self.stale[place] = None
                return None
            if errors and forgiving:
                del self.compiles[name]
            elif errors:
                return "\n".join(errors)
        self.stale[place] = set()
        return ""

    def _compile(self, asked: list[str]) -> list[str] | None:
        with self._lock:
            if self._live is None:
                java = next(run.java for run in self.runs.values() if run.java)
                folder = self._classes
                assert folder is not None
                self._live = Live([java, "-cp", str(folder), "ZvJavac"], folder)
            live = self._live
        answer = live.tell(_SPLIT.join(asked), 300)
        return [str(each) for each in answer] if isinstance(answer, list) else None

    # Running

    def get_ready(self, place: Path, folder: Path) -> bool:
        """Compile what runs the tests, into a folder."""
        found = True
        folder.mkdir(exist_ok=True)
        runs = {run.main: run for run in self.runs.values() if run.main}
        for main, run in runs.items():
            javac = Path(run.java).with_name("javac.exe" if os.name == "nt" else "javac")
            names = ("ZvJavac", "ZvReport", main)
            done = subprocess.run(
                [javac, "-nowarn", "-d", folder, "-cp", self._path_of(run, place, folder),
                 *(INJECT / f"{name}.java" for name in names)],
                capture_output=True, check=False,
            ) if javac.is_file() else None  # fmt: skip
            found = found and done is not None and done.returncode == 0
        self._classes = folder
        return found and bool(runs)

    def _path_of(self, run: Run, place: Path, folder: Path) -> str:
        paths = [path.replace("{here}", str(place)) for path in run.classpath]
        return os.pathsep.join([*paths, str(folder)])

    def commands(
        self, place: Path, where: Path, report: Path, modules: dict[str, list[str]], stop: bool,
        first: Sequence[tuple[str, str]],
    ) -> list[list[str]] | None:  # fmt: skip
        """How to run these classes of these modules. Nothing when only Maven knows.

        `first`: classes and tests to begin with.
        """
        if not self.works or self._classes is None:
            return None
        found = []
        for number, (module, classes) in enumerate(modules.items()):
            run = self.runs.get(module)
            if run is None or not run.main or not self.slow.isdisjoint(classes):
                return None
            listed = report.with_name(f"classes{number}")
            listed.write_text("\n".join(self._in_order(classes, first)), encoding="utf-8")
            options = [option.replace("{here}", str(place)) for option in run.options]
            folder = where / module / "target/surefire-reports"
            found.append([
                run.java, *options, "-cp", self._path_of(run, place, self._classes), run.main,
                str(folder), "stop" if stop else "go", str(listed),
            ])  # fmt: skip
        return found

    def _in_order(self, classes: Iterable[str], first: Sequence[tuple[str, str]]) -> Iterator[str]:
        """Single methods that may fail, then whole classes, the quick ones before the others."""
        classes, before = set(classes), {name for name, _ in first}
        for name, test in first:
            if name in classes and (method := _METHOD.fullmatch(test)):
                yield "#".join((f"{name}${method[1]}".rstrip("$."), method[2]))
        yield from sorted(classes, key=lambda c: (c not in before, self.seconds.get(c, 0.0)))

    def compare(self, expected: Mapping[str, Set[str]], found: Mapping[str, Set[str]]) -> None:
        """Which classes have all their tests pass without Maven, too, by the same names."""
        self.slow = {
            name for name, tests in expected.items() if not tests <= found.get(name, set())
        }
        self.works = len(self.slow) < len(expected)

    def close(self) -> None:
        if self._live is not None:
            self._live.close()


def _launcher(paths: Sequence[str]) -> list[str]:
    """What starts the platform, when only Maven's plugin has it: next to the engines."""
    if any("junit-platform-launcher" in path for path in paths):
        return []
    found = []
    for path in paths:
        engine = Path(path)
        if engine.name.startswith("junit-platform-engine"):
            name = engine.name.replace("engine", "launcher")
            found.append(engine.parents[2] / "junit-platform-launcher" / engine.parent.name / name)
    return [str(path) for path in found if path.is_file()]


def _remove_classes(out: Path, source: Path, options: Sequence[str]) -> None:
    """What was compiled from a file: a type that is not there any more stays otherwise."""
    roots = [Path(root) for root in options[options.index("-sourcepath") + 1].split(os.pathsep)
             if root] if "-sourcepath" in options else []  # fmt: skip
    for root in roots:
        if source.is_relative_to(root):
            folder = out / source.relative_to(root).parent
            for path in (
                *folder.glob(f"{source.stem}.class"),
                *folder.glob(f"{source.stem}$*.class"),
            ):
                path.unlink(missing_ok=True)


def by_module(units: Iterable[str], modules: dict[str, str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    for unit in units:
        found[modules.get(unit, ".")].append(unit)
    return dict(found)
