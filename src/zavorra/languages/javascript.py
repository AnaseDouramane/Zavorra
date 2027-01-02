"""The test tools of JavaScript and TypeScript."""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import JAVASCRIPT, TYPESCRIPT
from zavorra.languages.toolchain import (
    INJECT,
    Around,
    Case,
    Check,
    Toolchain,
    insert,
    junit,
    matches,
    nearest,
    number,
    read_json,
    relative,
    same,
)  # fmt: skip

_TOOLS = ("vitest", "jest", "mocha", "bun", "node")
_NAMES = {
    "vitest": r"(^|[\s/])vitest(\.mjs)?(?=\s|$)",
    "jest": r"(^|[\s/])(jest(\.js)?|react-scripts\s+test|craco\s+test)(?=\s|$)",
    "mocha": r"(^|[\s/])_?mocha(\.js)?(?=\s|$)",
    "bun": r"(^|\s)bun\s+(--\S+\s+)*test(?=\s|$)",
    "node": r"(^|\s)node\s.*--test(?=\s|$)|(^|\s)tsx\s.*--test(?=\s|$)",
}
_DROPPED = re.compile(  # options that would get in the way, or that are there again below
    r"^--?(watch(All)?|w|ui|ci|coverage[\w.]*|collectCoverage\w*|json|outputFile\S*|reporters?|R|"
    r"verbose|silent|bail|b|maxWorkers|maxConcurrency|runInBand|i|parallel|passWithNoTests|"
    r"onlyChanged|o|changedSince|findRelatedTests|updateSnapshot|u|update|run|typecheck|open|"
    r"exit|test-reporter\S*|experimental-test-coverage|color|colors|notify|logHeapUsage)(=.*)?$"
)
_WITH_VALUE = {
    "--reporter", "-R", "--reporters", "--maxWorkers", "--outputFile", "--coverageReporters",
    "--coverageDirectory", "--test-reporter", "--test-reporter-destination", "--changedSince",
}  # fmt: skip
_TYPES = ("typecheck", "type-check", "check-types", "check:types", "types:check", "test:types",
          "tsc", "types", "typecheck:all")  # fmt: skip
_RUNS = re.compile(
    r"\s*(?:(?:npm|pnpm|yarn|bun)\s+(?:run\s+|-s\s+)*|(?:run-[sp]|npm-run-all)\s+)(.+)"
)
_ERRORS = r"^(\S[^\n(]*)\(\d+,\d+\): (error TS\d+: .*)$"
CONFIGS = {
    "vitest": ("vitest.config.*", "vitest.workspace.*"),
    "jest": ("jest.config.*",),
    "mocha": (".mocharc*",),
}


@dataclass(eq=False)
class NodeTool(Toolchain):
    kind: str = ""
    entry: list[str] = field(default_factory=list)  # how to start it
    options: list[str] = field(default_factory=list)  # that the script of the project gives
    variables: dict[str, str] = field(default_factory=dict)  # and those of the environment
    patterns: list[str] = field(default_factory=list)  # where its tests are

    @property
    def builds(self) -> bool:
        return any(check.builds for choice in self.checks for check in choice)

    def above(self) -> Toolchain | None:
        for folder in self.directory.parents:
            if not folder.is_relative_to(self.root):
                break
            if tool := _tool(self.root, folder, self.args):
                return tool
        return None

    def environment(self) -> dict[str, str]:
        return {
            **self.variables,
            "BROWSER": "none",
            "NEXT_TELEMETRY_DISABLED": "1",
        }

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        here = self.where(place)
        start = [part.replace("$PLACE", str(place)) for part in self.entry] + self.options
        some = [os.path.relpath(place / unit, here) for unit in units or ()]
        if units is None and self.kind in {"node", "mocha", "bun"}:
            some = self._expand(here)
        limits = [f"--maxWorkers={workers}"]
        if self.kind == "vitest":
            command = [
                *start, "run", *some, "--reporter=json", f"--outputFile={report}",
                "--coverage.enabled=false", "--passWithNoTests", *(["--bail=1"] if stop else []),
            ]  # fmt: skip
        elif self.kind == "jest":
            command = [
                *start, "--json", f"--outputFile={report}", "--coverage=false", "--ci",
                "--passWithNoTests", *limits, f"--cacheDirectory={place.parent / 'jest'}",
                *(["--bail=1"] if stop else []), *(["--runTestsByPath", *some] if some else []),
            ]  # fmt: skip
        elif self.kind == "mocha":
            command = [
                *start, "--reporter=json", f"--reporter-option=output={report}",
                f"--require={INJECT / 'mocha.cjs'}", *(["--bail"] if stop else []), *some,
            ]  # fmt: skip
        elif self.kind == "bun":
            command = [
                *start, "--reporter=junit", f"--reporter-outfile={report}",
                f"--preload={INJECT / 'preload.cjs'}", *(["--bail"] if stop else []),
                *(f"./{path}" for path in some),
            ]  # fmt: skip
        else:
            command = [
                *start, f"--test-reporter={(INJECT / 'reporter.mjs').as_uri()}",
                f"--test-reporter-destination={report}", f"--test-concurrency={workers}", *some,
            ]  # fmt: skip
        return [[*command, *self.args]]

    def _expand(self, here: Path) -> list[str]:
        """The files that a shell would put in place of `test/*.js`."""
        found: list[str] = []
        for pattern in self.patterns:
            names = sorted(glob.glob(pattern, root_dir=here, recursive=True))
            found += names if names and any(sign in pattern for sign in "*?[") else [pattern]
        return found

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        if self.kind == "bun":
            cases = []
            for case, status, seconds in junit([report]):
                file = relative(case.get("file") or "", place)
                file = (self.directory.relative_to(self.root) / file).as_posix()
                name = f"{case.get('classname')} > {case.get('name')}"
                cases.append(Case(file, name, status, seconds))
            return cases
        if self.kind == "node":
            tests = [json.loads(line) for line in _lines(report)]
            return [Case(_own(relative(test["file"], place)), *_status(test)) for test in tests]
        found = read_json(report)
        if self.kind == "mocha":
            if not found and (start := re.search(r"^\{$", log, re.MULTILINE)):
                with_end = log[start.start() : log.rfind("\n}") + 2]
                try:
                    found = json.loads(with_end)
                except ValueError:
                    found = {}
            return self._of_mocha(found, place)
        return [
            Case(
                relative(str(file.get("name", "")), place),
                " > ".join([*test.get("ancestorTitles", ()), test.get("title", "")]),
                {"passed": "passed", "failed": "failed"}.get(test.get("status", ""), "skipped"),
                number(test.get("duration")) / 1000,
            )
            for file in _dicts(found.get("testResults"))
            for test in _dicts(file.get("assertionResults"))
        ]

    def _of_mocha(self, found: dict[str, Any], place: Path) -> list[Case]:
        cases = []
        for key, status in (("passes", "passed"), ("failures", "failed"), ("pending", "skipped")):
            for test in _dicts(found.get(key)):
                file = relative(str(test.get("file") or ""), place)
                seconds = number(test.get("duration")) / 1000
                cases.append(Case(file, str(test.get("fullTitle")), status, seconds))
        return cases

    def test_files(self, units: Iterable[str]) -> set[Path]:
        return {self.root / unit for unit in units if unit}

    def traces(self, parts: CodePieces) -> bool:
        return parts.language in {JAVASCRIPT, TYPESCRIPT}

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        texts: dict[tuple[int, int], str] = {}
        for count, probe in enumerate(parts.probes):
            call = f"__zvh({first + count})"
            place = (probe.line, probe.column)
            if probe.end is None:
                texts[place] = f"{call};{texts.get(place, '')}"
            else:
                texts[place] = f"{texts.get(place, '')}({call},"
                texts[probe.end] = f"){texts.get(probe.end, '')}"
        begin = parts.beginning
        if begin is None:
            return parts.file.source
        kind = ":any" if parts.language is TYPESCRIPT else ""
        texts[begin] = _HIT.replace("$", kind) + texts.get(begin, "")
        source = insert(parts.file.source, around(texts))
        if self.builds:  # the compiler would complain of them
            first_line = re.match(r"(#!.*\n)?", source)
            at = first_line.end() if first_line else 0
            source = f"{source[:at]}// @ts-nocheck\n{source[at:]}"
        return source

    def tracing(self, hits: Path) -> dict[str, str]:
        preload = json.dumps(str(INJECT / "preload.cjs"))
        return {"ZAVORRA_HITS": str(hits), "NODE_OPTIONS": f"$OLD --require {preload}"}

    def unit_of(self, place: Path, key: str) -> str | None:
        return relative(key, place) if key else None


_HIT = (  # which test file it is, each tool knows in its own way
    "function __zvh(n$){var g$=globalThis,p$=g.process,k$,w$=g.__vitest_worker__;"
    "if(!p||!p.__zv)return;"
    "try{k=w?w.filepath:g.expect&&g.expect.getState?g.expect.getState().testPath:void 0}catch(e){}"
    "p.__zv(n,k)}"
)


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[NodeTool]:
    """The test tools of the packages that these files are in."""
    found: dict[Path, NodeTool] = {}
    for path in files:
        for folder in path.parents:
            if (folder / "package.json").is_file() and folder not in found:
                tool = _tool(root, folder, list(args))
                if tool is not None:
                    found[folder] = tool
            if folder in found or folder == root:
                break
    tools = [*found.values(), *_dependents(root, found, list(args))]
    typed = any(path.suffix in TYPESCRIPT.suffixes for path in files)
    if typed:
        for tool in tools:
            tool.checks = _type_checks(root, tool)
    return tools


def build_first(tools: Iterable[Toolchain]) -> list[str]:
    """Build each package before its tests, which load what comes out of it. Returns how."""
    found = []
    for tool in tools:
        if isinstance(tool, NodeTool) and not tool.builds and (check := _build(tool)):
            tool.checks = [[check], *tool.checks]
            found.append(check.name)
    return found


def _build(tool: NodeTool) -> Check | None:
    scripts = _scripts(tool.directory)
    name = next((n for n in ("build", "compile", "pretest") if n in scripts), None)
    if name is not None:
        manager = _manager(tool.root, tool.directory)
        command = (shutil.which(manager) or manager, "run", name)
        return Check(f"{manager} run {name}", command, first=True, builds=True)
    # `tsc && node --test dist/`
    compilers = [part for part in _parts(scripts, "test") if re.match(r"(npx\s+)?tsc\b", part)]
    if not compilers:
        return None
    line = f"PATH={_programs(tool.root, tool.directory)}:$PATH && {compilers[0]}"
    return Check(compilers[0], ("sh", "-c", line), first=True, builds=True)


def _manager(root: Path, folder: Path) -> str:
    """What installs the packages of this one."""
    locks = {
        "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
        "package-lock.json": "npm",
    }  # fmt: skip
    where = nearest(folder / "package.json", root, *locks)
    found = [name for lock, name in locks.items() if where is not None and (where / lock).exists()]
    return found[0] if found and shutil.which(found[0]) else "npm"


def _programs(root: Path, folder: Path) -> str:
    """Where the programs of the packages are, as in a script."""
    return shlex.quote(
        os.pathsep.join(
            os.path.relpath(parent / "node_modules" / ".bin", folder)
            for parent in (folder, *folder.parents)
            if parent.is_relative_to(root)
        )
    )


def _scripts(folder: Path) -> dict[str, str]:
    package = read_json(folder / "package.json")
    return {str(k): str(v) for k, v in dict(package.get("scripts") or {}).items()}


def _dependents(root: Path, found: dict[Path, NodeTool], args: list[str]) -> list[NodeTool]:
    """Those of the packages that use these, in a repository with more than one."""
    if not found or root in found:
        return []
    packages = {
        path.parent: read_json(path)
        for pattern in ("*/package.json", "*/*/package.json", "*/*/*/package.json")
        for path in root.glob(pattern)
        if "node_modules" not in path.parts
    }
    names = {str(packages[folder].get("name")) for folder in found if folder in packages}
    others: dict[Path, NodeTool] = {}
    while True:
        fresh = [
            folder
            for folder, package in packages.items()
            if folder not in found
            and folder not in others
            and names & _dependencies(package).keys()
        ]
        for folder in fresh:
            tool = _tool(root, folder, args)
            if tool is None:
                packages.pop(folder)
            else:
                others[folder] = tool
                names.add(str(packages[folder].get("name")))
        if not fresh:
            return list(others.values())


def _dependencies(package: dict[str, Any]) -> dict[str, str]:
    return {
        name: str(version)
        for key in ("dependencies", "devDependencies", "peerDependencies")
        for name, version in dict(package.get(key) or {}).items()
    }


def _tool(root: Path, folder: Path, args: list[str]) -> NodeTool | None:
    package = read_json(folder / "package.json")
    scripts = _scripts(folder)
    usual = ("test", "test:unit", "unit", "test:ci", "test:node")
    order: list[str] = [name for name in usual if name in scripts]
    order += [name for name in scripts if name.startswith("test") and name not in order]
    for name in order:
        for part in _parts(scripts, name):
            for kind in _TOOLS:
                if re.search(_NAMES[kind], part) and (
                    tool := _from_script(root, folder, kind, part, args)
                ):
                    return tool
    needed = _dependencies(package)
    for kind in ("vitest", "jest", "mocha"):
        if (kind in needed or any(any(folder.glob(name)) for name in CONFIGS[kind])) and (
            entry := _entry(root, folder, kind)
        ):
            return NodeTool(root, folder, args, name=kind, kind=kind, entry=entry)
    return None


def _parts(scripts: dict[str, str], name: str, seen: frozenset[str] = frozenset()) -> list[str]:
    """The commands of a script, also those of the scripts that it runs."""
    if name in seen or name not in scripts:
        return []
    found = []
    for part in re.split(r"&&|\|\||;|\s&\s", scripts[name]):
        inner = None if re.search(_NAMES["bun"], part) else _RUNS.match(part)
        names = [word for word in inner[1].split() if word in scripts] if inner else []
        for other in names:
            found += _parts(scripts, other, seen | {name})
        if not names:
            found.append(part.strip())
    return found


def _from_script(
    root: Path, folder: Path, kind: str, part: str, args: list[str]
) -> NodeTool | None:
    try:
        words = shlex.split(part)
    except ValueError:
        return None
    variables = {}
    for word in words:
        if match := re.fullmatch(r"([A-Z_][A-Z0-9_]*)=(.*)", word):
            value = match[2]
            variables[match[1]] = f"$OLD {value}" if match[1] == "NODE_OPTIONS" else value
    match = re.search(_NAMES[kind], part)
    assert match is not None
    if kind == "node":
        start = next(n for n, word in enumerate(words) if word in {"node", "tsx"})
        rest = words[start + 1 :]
        entry = ["node"]
        if words[start] == "tsx":
            entry += ["--import", "tsx"]
        while rest and rest[0] != "--test":
            entry.append(rest.pop(0))
        entry.append("--test")
        rest = rest[1:]
    elif kind == "bun":
        entry, rest = ["bun", "test"], words[words.index("test") + 1 :]
    else:
        found = _entry(root, folder, "react-scripts" if "react-scripts" in part else kind)
        if found is None:
            return None
        entry = found
        if "react-scripts" in part:
            entry += ["test", "--watchAll=false"]
        flags = re.search(r"(^|\s)node\s+((?:-\S+\s+)+)\S*" + kind, part)
        if flags:
            entry[1:1] = shlex.split(flags[2])
        names = {kind, f"_{kind}", "test"} if "scripts" in part or "craco" in part else {kind}
        last = max(
            n for n, word in enumerate(words)
            if re.sub(r"\.m?js$", "", word.rsplit("/", 1)[-1]) in names | {f"_{kind}"}
        )  # fmt: skip
        rest = words[last + 1 :]
    options, patterns = _options(rest, kind)
    selects = True
    if kind == "mocha":
        config = read_json(folder / ".mocharc.json") or dict(
            read_json(folder / "package.json").get("mocha") or {}
        )
        other = [path for path in folder.glob(".mocharc*") if path.suffix != ".json"]
        selects = not config.get("spec") and not any(matches(r"\bspec\b", p) for p in other)
        if not patterns and selects:
            patterns = ["./test"]
    if kind in {"vitest", "jest"}:
        options += [word for word in patterns if word not in {"run", "dev", "watch"}]
        patterns = []
    return NodeTool(
        root, folder, args, name=kind, kind=kind, entry=entry, options=options,
        variables=variables, patterns=patterns, selects=selects,
    )  # fmt: skip


def _options(words: list[str], kind: str) -> tuple[list[str], list[str]]:
    """What a script gives to a tool: options to keep, and files."""
    options: list[str] = []
    files: list[str] = []
    skip = False
    for index, word in enumerate(words):
        if skip:
            skip = False
        elif word in {"|", ">", "2>&1", "--"}:
            break
        elif _DROPPED.match(word) and not (kind == "mocha" and word == "-w"):
            skip = word in _WITH_VALUE
        elif word.startswith("-"):
            options.append(word)
            following = words[index + 1] if index + 1 < len(words) else "-"
            if "=" not in word and not following.startswith("-") and word not in _FLAGS:
                options.append(following)
                skip = True
        else:
            files.append(word)
    return options, files


_FLAGS = {
    "--forceExit", "--detectOpenHandles", "--globals", "--no-cache", "--recursive", "--exit",
    "--check-leaks", "--full-trace", "--inline-diffs", "--no-isolate", "--dom", "--no-watchman",
    "--env-file-if-exists", "--no-warnings", "--experimental-strip-types", "--expose-gc",
    "--no-coverage", "--no-file-parallelism", "--errorOnDeprecated", "--enable-source-maps",
    "--experimental-test-module-mocks", "--no-deprecation", "--trace-deprecation", "--isolate",
    "--experimental-test-snapshots", "--test-force-exit", "--test-only", "--no-threads",
}  # fmt: skip


def _entry(root: Path, folder: Path, name: str) -> list[str] | None:
    """How to start a tool that is in some `node_modules`."""
    package = _installed(root, folder, name)
    if package is None:
        return None
    given = read_json(package / "package.json").get("bin")
    script = given if isinstance(given, str) else dict(given or {}).get(name)
    if not isinstance(script, str):
        return None
    return ["node", f"$PLACE/{(package / script).relative_to(root).as_posix()}"]


def _installed(root: Path, folder: Path, name: str) -> Path | None:
    for parent in (folder, *folder.parents):
        if (parent / "node_modules" / name / "package.json").is_file():
            return parent / "node_modules" / name
        if parent == root:
            break
    return None


def _type_checks(root: Path, tool: NodeTool) -> list[list[Check]]:
    folder = tool.directory
    while not (folder / "tsconfig.json").is_file():
        if folder == root:
            return []
        folder = folder.parent
    compiler = _installed(root, folder, "typescript")
    if compiler is None:
        return []
    there = os.path.relpath(folder, tool.directory)
    entry = os.path.relpath(compiler / "bin" / "tsc", tool.directory)
    scripts = _scripts(folder)
    bins = _programs(root, folder)
    choices = [
        Check(
            "tsc --noEmit",
            ("node", str(INJECT / "types.cjs"), str(compiler), str(folder / "tsconfig.json")),
            live=True,
        )
    ]
    for name in _TYPES:
        script = scripts.get(name, "")
        if re.search(r"(^|\s)(vue-|svelte-)?(tsc|tsgo|check)(\s|$)", script) and not re.search(
            r"--watch|\s-w\b|\bnpm\b|\bpnpm\b|\byarn\b|\bturbo\b", script
        ):
            full = f"cd {shlex.quote(there)} && PATH={bins}:$PATH && {script}"
            choices.append(Check(script, ("sh", "-c", full), errors=_ERRORS))
    plain = "node", entry, "--noEmit", "-p", os.path.join(there, "tsconfig.json")
    if matches(r'"references"\s*:', folder / "tsconfig.json"):
        choices.append(
            Check("tsc -b --noEmit", ("node", entry, "-b", "--noEmit", there), errors=_ERRORS)
        )
    choices.append(
        Check(
            "tsc --noEmit",
            (*plain, "--incremental", "--tsBuildInfoFile", "../.zavorra-types"),
            errors=_ERRORS,
        )
    )
    choices.append(Check("tsc --noEmit", plain, errors=_ERRORS))
    return [choices]


def _status(test: dict[str, Any]) -> tuple[str, str, float]:
    return str(test["name"]), str(test["status"]), number(test["seconds"])


def _own(file: str) -> str:
    """A test file, or nothing when a package has made the test: who used it is not known."""
    return "" if "node_modules" in Path(file).parts else file


def _lines(path: Path) -> list[str]:
    try:
        return [line for line in path.read_text(encoding="utf-8").split("\n") if line]
    except OSError:
        return []


def _dicts(found: object) -> list[dict[str, Any]]:
    return [each for each in found if isinstance(each, dict)] if isinstance(found, list) else []
