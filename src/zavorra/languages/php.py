"""PHP, with PHPUnit or Pest."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import PHP
from zavorra.languages.toolchain import (
    INJECT,
    QUIET,
    Around,
    Case,
    Check,
    Toolchain,
    insert,
    junit,
    nearest,
    same,
)


@dataclass(eq=False)
class PhpUnit(Toolchain):
    program: str = "vendor/bin/phpunit"
    tells: bool = False  # which tests made PHP complain

    def tracing(self, hits: Path) -> dict[str, str]:
        return {"ZAVORRA_HITS": str(hits)}

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        command = [
            "php", "-d", f"auto_prepend_file={INJECT / 'probe.php'}", "-d", "memory_limit=-1",
            self.program, f"--log-junit={report}", "--no-coverage",
        ]  # fmt: skip
        if self.tells:
            command.append(f"--log-events-text={report}.events")
        if stop:
            command += ["--stop-on-error", "--stop-on-failure"]
        if units is not None:
            names = "|".join(re.escape(unit) for unit in units)
            command.append(f"--filter=/^(P\\\\)?({names})(::|$)/")
        return [[*command, *self.args]]

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = [
            Case(
                (case.get("class") or (case.get("classname") or "").replace(".", "\\")),
                case.get("name") or "", status, seconds,
            )
            for case, status, seconds in junit([report])
        ]  # fmt: skip
        try:
            events = Path(f"{report}.events").read_text("utf-8", "replace")
        except OSError:
            return cases
        # A variable that nothing sets is a warning, and the test goes on.
        bad = set(re.findall(r"^Test Triggered PHP \w+ \((.*?)\)", events, re.MULTILINE))
        for test in re.findall(r"^Test Finished \((.*)\)$", events, re.MULTILINE):
            unit, _, name = test.partition("::")
            status = "failed" if test in bad else "passed"
            cases.append(Case(unit, f"{name}{QUIET}", status, 0.0))
        return cases

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is PHP

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        texts = {(p.line, p.column): f"\\zvHit({first + n});" for n, p in enumerate(parts.probes)}
        return insert(parts.file.source, around(texts))

    def unit_of(self, place: Path, key: str) -> str | None:
        return key.removeprefix("P\\") or None


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    found: dict[Path, Toolchain] = {}
    for path in files:
        for name in ("vendor/bin/pest", "vendor/bin/phpunit"):
            folder = nearest(path, root, name)
            if folder is not None:
                checks = []
                if (folder / "vendor/bin/phpstan").exists() and any(folder.glob("phpstan*.neon*")):
                    command = ("php", "-d", "memory_limit=-1", "vendor/bin/phpstan", "analyse",
                               "--error-format=raw", "--no-progress")  # fmt: skip
                    errors = r"^(\S+?\.php):\d+:(.*)$"
                    checks = [[Check("phpstan", command, errors=errors, keeps=True)]]
                tells = (folder / "vendor/phpunit/phpunit/src/Event").is_dir()
                found.setdefault(
                    folder,
                    PhpUnit(
                        root, folder, list(args), name=name, program=name, checks=checks,
                        tells=tells,
                    ),
                )  # fmt: skip
                break
    return list(found.values())
