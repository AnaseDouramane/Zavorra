"""Find how a project runs its tests."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from zavorra.languages import dotnet, golang, javascript, jvm, php, ruby, rust
from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import JAVASCRIPT, TYPESCRIPT
from zavorra.languages.toolchain import Around, Case, Toolchain, same


@dataclass(eq=False)
class Command(Toolchain):
    """Any command that says with its exit code whether the tests pass."""

    line: str = ""
    selects: bool = False
    knows_tests: bool = False

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        return [["cmd", "/c", self.line] if os.name == "nt" else ["sh", "-c", self.line]]

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        return []

    def traces(self, parts: CodePieces) -> bool:
        return getattr(parts, "language", None) in {JAVASCRIPT, TYPESCRIPT}

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        return javascript.NodeTool(self.root, self.directory).instrument(parts, first, around)

    def tracing(self, hits: Path) -> dict[str, str]:
        return javascript.NodeTool(self.root, self.directory).tracing(hits)

    def unit_of(self, place: Path, key: str) -> str | None:
        return None


def command(root: Path, directory: Path, line: str) -> Toolchain:
    return Command(root, directory, name=line, line=line)


def find(language: str, root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    if language not in _FIND:
        return []
    found: list[Toolchain] = [*_FIND[language](root, list(files), args)]
    return found


_FIND: dict[str, Callable[[Path, list[Path], Sequence[str]], Sequence[Toolchain]]] = {
    "JavaScript": javascript.find_tools,
    "Go": golang.find_tools,
    "Rust": rust.find_tools,
    "Java": jvm.find_tools,
    "C#": dotnet.find_tools,
    "PHP": php.find_tools,
    "Ruby": ruby.find_tools,
}
