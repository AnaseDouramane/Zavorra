"""Ruby, with RSpec or Minitest."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import RUBY
from zavorra.languages.toolchain import (
    INJECT,
    Case,
    Toolchain,
    insert,
    matches,
    nearest,
    number,
    read_json,
    relative,
)  # fmt: skip

_MINITEST = ("*_test.rb", "test_*.rb", "*_spec.rb", "spec_*.rb")


@dataclass(eq=False)
class RubyTool(Toolchain):
    start: list[str] = field(default_factory=list)  # such as `bundle exec`

    def environment(self) -> dict[str, str]:
        return {"RUBYOPT": f"$OLD -r{INJECT / 'probe.rb'}"}

    def test_files(self, units: Iterable[str]) -> set[Path]:
        return {self.root / unit for unit in units if unit}

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is RUBY

    def instrument(self, parts: CodePieces, first: int) -> str:
        texts = {
            (p.line, p.column): f"$zv_hit&.call({first + n});" for n, p in enumerate(parts.probes)
        }
        return insert(parts.file.source, texts)

    def unit_of(self, place: Path, key: str) -> str | None:
        return relative(key, place) if key else None

    def _file(self, name: str, place: Path) -> str:
        path = Path(name)
        return relative(str(path if path.is_absolute() else self.where(place) / path), place)


@dataclass(eq=False)
class RSpec(RubyTool):
    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        files = [str(place / unit) for unit in units or ()]
        fail = ["--fail-fast"] if stop else ["--no-fail-fast"]
        return [
            [*self.start, "rspec", "--format=json", f"--out={report}", *fail, *self.args, *files]
        ]

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        found = read_json(report)
        return [
            Case(
                self._file(each.get("file_path", ""), place),
                each.get("full_description", ""),
                {"passed": "passed", "failed": "failed"}.get(each.get("status", ""), "skipped"),
                number(each.get("run_time")),
            )
            for each in found.get("examples", ())
        ]


@dataclass(eq=False)
class Minitest(RubyTool):
    def environment(self) -> dict[str, str]:
        return {**super().environment(), "RAILS_ENV": "test", "RACK_ENV": "test"}

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        here = self.where(place)
        files = [place / unit for unit in units or ()]
        if units is None:
            files = sorted({path for name in _MINITEST for path in here.glob(f"test/**/{name}")})
        program = "require ARGV.shift;ARGV.take_while{|f| f != '--'}.each{|f| require f};ARGV.clear"
        return [
            [
                *self.start, "ruby", "-Ilib", "-Itest", "-e", program,
                str(INJECT / "minitest.rb"), *map(str, files), "--", str(report), *self.args,
            ]
        ]  # fmt: skip

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        try:
            lines = report.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [
            Case(self._file(file, place), name, status, seconds)
            for file, name, status, seconds in map(json.loads, lines)
        ]


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    found: dict[Path, Toolchain] = {}
    for path in files:
        folder = nearest(path, root, "Gemfile", "*.gemspec", ".rspec", "Rakefile")
        if folder is None or folder in found:
            continue
        start = ["bundle", "exec"] if (folder / "Gemfile").exists() else []
        if (folder / "spec").is_dir():
            found[folder] = RSpec(root, folder, list(args), name="rspec", start=start)
        elif (folder / "test").is_dir() and any(
            matches(r"[Mm]initest|ActiveSupport|test_helper|test/unit", test)
            for test in folder.glob("test/**/*.rb")
        ):
            found[folder] = Minitest(root, folder, list(args), name="minitest", start=start)
    return list(found.values())
