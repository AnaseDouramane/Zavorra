"""Ruby, with RSpec or Minitest."""

from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import RUBY
from zavorra.languages.toolchain import (
    ANY,
    INJECT,
    Around,
    Case,
    Toolchain,
    insert,
    matches,
    nearest,
    number,
    read_json,
    relative,
    same,
)  # fmt: skip

MANY = 500  # examples to name one by one
_MINITEST = ("*_test.rb", "test_*.rb", "*_spec.rb", "spec_*.rb")


@dataclass(eq=False)
class RubyTool(Toolchain):
    """A unit is a test and its file: `spec/a_spec.rb [1:2]`, `test/a_test.rb ATest#test_b`."""

    most: int = 100_000
    named: int = MANY
    start: list[str] = field(default_factory=list)  # such as `bundle exec`

    def environment(self) -> dict[str, str]:
        return {"RUBYOPT": f"$OLD -r{INJECT / 'probe.rb'}"}

    def test_files(self, units: Iterable[str]) -> set[Path]:
        return {self.root / unit.split(" ")[0] for unit in units if unit}

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is RUBY

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        texts = {
            (p.line, p.column): f"$zv_hit&.call({first + n});" for n, p in enumerate(parts.probes)
        }
        return insert(parts.file.source, around(texts))

    def unit_of(self, place: Path, key: str) -> str | None:
        file, _, test = key.partition("\t")
        return f"{relative(file, place)} {test or ANY}" if file else None

    def _file(self, name: str, place: Path) -> str:
        path = Path(name)
        return relative(str(path if path.is_absolute() else self.where(place) / path), place)


@dataclass(eq=False)
class RSpec(RubyTool):
    seed: int | None = None  # of the order, when it is another one each time

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        files: dict[str, list[str]] = defaultdict(list)
        for unit in units or ():
            name, _, test = unit.partition(" ")
            files[name].append(test.strip("[]"))
        some = len(units or ()) <= MANY
        names = [
            f"{place / name}[{','.join(tests)}]" if some and all(tests) else str(place / name)
            for name, tests in files.items()
        ]
        fail = ["--fail-fast"] if stop else ["--no-fail-fast"]
        if self.seed is not None and not any(re.match(r"--(seed|order)\b", a) for a in self.args):
            fail.append(f"--seed={self.seed}")
        return [
            [*self.start, "rspec", "--format=json", f"--out={report}", *fail, *self.args, *names]
        ]

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        found = read_json(report)
        if self.seed is None and isinstance(found.get("seed"), int):
            self.seed = found["seed"]  # a test that needs another before it has to have it always
        cases = []
        for each in found.get("examples", ()):
            name, _, place_in = each.get("id", "").partition("[")
            file = self._file(name or each.get("file_path", ""), place)
            status = {"passed": "passed", "failed": "failed"}.get(each.get("status", ""), "skipped")
            cases.append(
                Case(
                    f"{file} [{place_in}" if place_in else file, each.get("full_description", ""),
                    status, number(each.get("run_time")), file,
                )
            )  # fmt: skip
        return cases


@dataclass(eq=False)
class Minitest(RubyTool):
    def environment(self) -> dict[str, str]:
        return {**super().environment(), "RAILS_ENV": "test", "RACK_ENV": "test", "SEED": "1"}

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        here = self.where(place)
        files = sorted({place / unit.split(" ")[0] for unit in units or ()})
        if units is not None:
            names = [unit.partition(" ")[2] for unit in units]
            Path(f"{report}.tests").write_text("\n".join(names), encoding="utf-8")
        if units is None:
            files = sorted({path for name in _MINITEST for path in here.glob(f"test/**/{name}")})
        program = (
            "require ARGV.shift; zv = ARGV.shift(ARGV.index('--')); ARGV.shift(3);"
            "zv.each { |file| $zv_file = file; require file }"
        )
        return [
            [
                *self.start, "ruby", "-Ilib", "-Itest", "-e", program,
                str(INJECT / "minitest.rb"), *map(str, files), "--", str(report),
                "stop" if stop else "all", *self.args,
            ]
        ]  # fmt: skip

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        try:
            lines = report.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [
            Case(f"{file} {name}", name, status, seconds, file)
            for path, name, status, seconds in map(json.loads, lines)
            for file in [self._file(path, place)]
        ]


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    found: list[Toolchain] = []
    folders = {nearest(path, root, "Gemfile", "*.gemspec", ".rspec", "Rakefile") for path in files}
    for folder in sorted(folder for folder in folders if folder is not None):
        start = ["bundle", "exec"] if (folder / "Gemfile").exists() else []
        rspec = any(folder.glob("spec/**/*_spec.rb"))
        minitest = any(
            matches(r"[Mm]initest|ActiveSupport|test_helper|test/unit", test)
            for test in folder.glob("test/**/*.rb")
        )
        if rspec and (start or shutil.which("rspec") or not minitest):
            found.append(RSpec(root, folder, list(args), name="rspec", start=start))
        if minitest:
            found.append(Minitest(root, folder, list(args), name="minitest", start=start))
    return found
