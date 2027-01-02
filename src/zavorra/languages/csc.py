"""C# without MSBuild, for most tries: it takes seconds to find out that there is little to do.

Its log has the command line of each call of the compiler. With that, a try calls the compiler only
for what has changed, puts what comes out where MSBuild has put it, and runs the tests from there.
All this is for tries: the run at the end is that of `dotnet`.
"""

from __future__ import annotations

import filecmp
import os
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

LOG = "zavorra-build.log"
PROBE = "ZavorraProbe.cs"
_CALL = re.compile(
    r'^\s*(?:\d+>)?\s*(?:"?[^"\n]*?dotnet(?:\.exe)?"? exec )?'
    r'"?(\S[^"\n]*?[\\/]csc(?:\.dll|\.exe)?)"? '
    r"(/noconfig .*)\n\s*(?:\d+>)?\s*Compilation request (.*?)(?: \([^()]*\))?, PathToTool=",
    re.MULTILINE,
)
_PART = re.compile(r'(?:[^\s"]|"[^"]*")+')
_OPTION = re.compile(r"/[\w?]+([+-]|:.*)?$", re.DOTALL)
_BESIDE = ("dll", "exe", "pdb", "xml")
_MADE = ("bin", "obj")


@dataclass(eq=False)
class Compile:
    """A call of the compiler, for a project and a version of .NET. `{here}`: a copy of it all."""

    program: str
    folder: str  # of the project, from the repository
    options: list[str]  # with the quotes that they came with
    sources: set[Path] = field(default_factory=set)  # from the repository
    needs: set[str] = field(default_factory=set)  # libraries in the copy, from the repository
    out: str = ""
    inner: str = ""  # its reference assembly, and the one that others read
    outer: str = ""
    copies: dict[str, list[str]] = field(default_factory=dict)  # where else each file goes

    @property
    def everywhere(self) -> list[str]:
        return [path for paths in self.copies.values() for path in paths]


@dataclass
class Direct:
    root: Path
    pipe: str  # of the compiler that stays there
    calls: list[Compile] = field(default_factory=list)  # each after those that it needs
    works: bool = False
    todo: dict[Path, set[int]] = field(default_factory=dict)  # by copy: what is not up to date
    used: dict[Path, set[int]] = field(default_factory=dict)  # and what MSBuild has not built

    # What MSBuild says

    def hear(self, place: Path, log: str, projects: Iterable[str]) -> None:
        """Learn how everything compiles from the log of a build from nothing."""
        folders: dict[str, list[str]] = {}
        for project in projects:
            folders.setdefault(Path(project).stem, []).append(Path(project).parent.as_posix())
        for program, line, name in _CALL.findall(log):
            parts = _PART.findall(line.strip())
            for folder in folders.get(Path(name).stem if name.endswith("proj") else name, ()):
                call = self._read(place, folder, program, parts)
                if call is not None:
                    self.calls.append(call)
                    break

    def _read(self, place: Path, folder: str, program: str, parts: Iterable[str]) -> Compile | None:
        here = str(place)
        call = Compile(program, folder, [])
        for part in parts:
            plain = part.replace('"', "")
            option = _OPTION.match(plain) and not os.path.isfile(plain)
            if Path(plain).name == PROBE:  # it is only in the copy that says what runs
                continue
            if not option and plain.endswith(".cs"):
                path = Path(os.path.normpath(place / folder / plain))
                if not path.is_file():
                    return None  # it is another project with the same name
                if path.is_relative_to(place):
                    call.sources.add(path.relative_to(place))
            value = plain.partition(":")[2]
            if plain.startswith("/reference:"):
                value = value.partition("=")[2] or value
                path = Path(os.path.normpath(place / folder / value))
                if path.is_relative_to(place):
                    call.needs.add(path.relative_to(place).as_posix())
            elif plain.startswith(("/out:", "/refout:")):
                path = Path(os.path.normpath(place / folder / value))
                if not path.is_relative_to(place):
                    return None
                name = path.relative_to(place).as_posix()
                if plain.startswith("/out:"):
                    call.out = name
                else:
                    call.inner = name
                    call.outer = re.sub(r"/refint/([^/]+)$", r"/ref/\1", name)
            if part != "/noconfig":
                call.options.append(part.replace(here, "{here}"))
        return call if call.out and call.sources else None

    def keep(self, place: Path, programs: Iterable[str]) -> bool:
        """Only what these test programs are made from. Whether it is known where that goes."""
        wanted: set[str] = set(programs)
        by_name: dict[str, list[str]] = {}
        names = {Path(call.out).stem for call in self.calls}
        for folder, _, files in os.walk(place):
            for file in files:
                stem, _, kind = file.rpartition(".")
                if stem in names and kind in _BESIDE:
                    path = Path(folder, file).relative_to(place).as_posix()
                    by_name.setdefault(file, []).append(path)
        kept: list[Compile] = []
        for call in reversed(self.calls):
            for kind in _BESIDE:
                made = Path(call.out).with_suffix(f".{kind}").as_posix()
                if not (place / made).is_file():
                    continue
                call.copies[made] = [
                    other
                    for other in by_name.get(Path(made).name, ())
                    if other not in (made, call.inner, call.outer)
                    and filecmp.cmp(place / made, place / other, shallow=False)
                ]
            makes = {call.out, call.outer, *call.everywhere}
            if makes & wanted:
                wanted |= call.needs
                kept.append(call)
        self.calls = kept[::-1]
        found = {path for call in self.calls for path in call.everywhere}
        return bool(self.calls) and set(programs) <= found

    # Compiling

    def changed(self, place: Path, paths: Iterable[Path]) -> None:
        """These files are not as they were, given from the repository."""
        todo, paths = self._todo(place), set(paths)
        todo.update(n for n, call in enumerate(self.calls) if call.sources & paths)

    def _todo(self, place: Path) -> set[int]:
        """Everything in a copy that is new: what is there can come from some other try."""
        if place not in self.todo:
            self.everything(place)
        return self.todo[place]

    def everything(self, place: Path) -> None:
        self.todo[place] = set(range(len(self.calls)))

    def built(self, place: Path) -> None:
        """MSBuild has just built it."""
        self.todo[place] = set()

    def forget(self, place: Path) -> None:
        """Have MSBuild build again what it has not built itself."""
        for number in self.used.pop(place, set()):
            (place / self.calls[number].out).unlink(missing_ok=True)

    def build(self, place: Path) -> str | None:
        """Compile what is not up to date in a copy.

        Returns what is wrong, or None if only MSBuild knows.
        """
        todo = self._todo(place)
        for number, call in enumerate(self.calls):
            if number not in todo:
                continue
            self.used.setdefault(place, set()).add(number)
            code, said = self._compile(place, call)
            if code:
                if re.search(r"\.cs\(\d+,\d+\): error ", said):
                    return said
                self.works = False
                return None
            moved = set()
            for made, others in call.copies.items():
                for other in others:
                    if not filecmp.cmp(place / made, place / other, shallow=False):
                        shutil.copyfile(place / made, place / other)
                        moved.add(other)
            if call.outer:
                inner, outer = place / call.inner, place / call.outer
                moved.clear()
                if not outer.is_file() or not filecmp.cmp(inner, outer, shallow=False):
                    shutil.copyfile(inner, outer)
                    moved.add(call.outer)
            else:
                moved.add(call.out)
            todo.discard(number)
            todo.update(n for n, other in enumerate(self.calls) if other.needs & moved)
        return ""

    def _compile(self, place: Path, call: Compile) -> tuple[int, str]:
        answers = place / call.folder / "obj" / "zavorra.rsp"
        options = [option.replace("{here}", str(place)) for option in call.options]
        answers.write_text("\n".join(options), encoding="utf-8")
        start = ["dotnet", call.program] if call.program.endswith(".dll") else [call.program]
        try:
            done = subprocess.run(
                [*start, "/noconfig", f"/shared:{self.pipe}", "/keepalive:600", "/nologo",
                 "/skipanalyzers+", f"@{answers}"],
                cwd=place / call.folder, capture_output=True, text=True, errors="replace",
                check=False, timeout=600,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            return 1, str(error)
        return done.returncode, done.stdout + done.stderr

    def seeds(self, directory: Path) -> tuple[str, ...]:
        """The folders that hold what was built, from the one of the solution."""
        places = {Path(call.folder) for call in self.calls}
        paths = {path for call in self.calls for path in call.everywhere}
        places |= {
            Path(*parts[: parts.index("bin")])
            for path in paths
            if "bin" in (parts := Path(path).parts)
        }
        inside = os.path.relpath(directory, self.root)
        folders = [Path(os.path.relpath(place, inside)).as_posix() for place in places]
        names = [f"{folder}/{kind}" for folder in folders for kind in _MADE]
        return tuple(sorted(names))
