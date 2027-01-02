"""Go, with its own test tool."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from tree_sitter import Node

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import GO
from zavorra.languages.toolchain import (
    ANY,
    MANY_SWITCHES,
    Around,
    Case,
    Check,
    Toolchain,
    insert,
    nearest,
    same,
)

_PROBE = """// Package zvprobe writes down which lines run, and in which test.
package zvprobe

import (
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	lock    sync.Mutex
	names   = []string{{""}}
	running = map[uint32]bool{{}}
	one     uint32 // the test that runs, when it is the only one
	last    [{total}]uint32
	count   [{total}]uint32
	when    [{total}]int64
	told    = map[string]bool{{}}
	file    *os.File
	here, _ = os.Getwd()
	folder  = os.Getenv("ZAVORRA_HITS")
	off     = read()
)

func read() (off [{switches}]bool) {{
	for _, number := range strings.Split(os.Getenv("ZAVORRA_OFF"), ",") {{
		if n, err := strconv.Atoi(number); err == nil {{
			off[n] = true
		}}
	}}
	return off
}}

// On says whether a statement is there.
func On(n int) bool {{
	return !off[n]
}}

// Begin is for the first line of each test. What it returns is for the end.
func Begin(name string) func() {{
	lock.Lock()
	defer lock.Unlock()
	id := uint32(len(names))
	names = append(names, name)
	running[id] = true
	alone()
	return func() {{
		lock.Lock()
		defer lock.Unlock()
		delete(running, id)
		alone()
	}}
}}

func alone() {{
	atomic.StoreUint32(&one, 0)
	if len(running) == 1 {{
		for id := range running {{
			atomic.StoreUint32(&one, id)
		}}
	}}
}}

// Hit says that a line runs.
func Hit(n int) {{
	if folder == "" {{
		return
	}}
	id := atomic.LoadUint32(&one)
	if id != 0 {{
		if atomic.LoadUint32(&last[n]) != id {{
			atomic.StoreUint32(&last[n], id)
			lock.Lock()
			tell(n, names[id])
			lock.Unlock()
		}}
		return
	}}
	now := time.Now().UnixNano()
	if atomic.AddUint32(&count[n], 1) > 100 && now-atomic.LoadInt64(&when[n]) < 1000000 {{
		return
	}}
	atomic.StoreInt64(&when[n], now)
	name := caller()
	lock.Lock()
	defer lock.Unlock()
	if name != "" {{
		tell(n, name)
		return
	}}
	for id := range running {{
		tell(n, names[id])
	}}
	if len(running) == 0 {{
		tell(n, "")
	}}
}}

// The test that began this goroutine, if it is one.
func caller() string {{
	places := make([]uintptr, 200)
	frames := runtime.CallersFrames(places[:runtime.Callers(3, places)])
	for {{
		frame, more := frames.Next()
		name := frame.Function[strings.LastIndex(frame.Function, "/")+1:]
		if parts := strings.Split(name, "."); len(parts) > 1 {{
			for _, start := range []string{{"Test", "Example", "Fuzz"}} {{
				if strings.HasPrefix(parts[1], start) {{
					return parts[1]
				}}
			}}
		}}
		if !more {{
			return ""
		}}
	}}
}}

func tell(n int, name string) {{
	line := strconv.Itoa(n) + "\\t" + here + "\\t" + name + "\\n"
	if told[line] {{
		return
	}}
	told[line] = true
	if file == nil {{
		file, _ = os.CreateTemp(folder, "go")
	}}
	if file != nil {{
		_, _ = file.WriteString(line)
	}}
}}
"""
_TEST = re.compile(r"(Test|Example|Fuzz)(?![a-z])\w*")
MANY = 200  # tests to name one by one


@dataclass(eq=False)
class GoTool(Toolchain):
    """A unit is a test function, `import/path TestName`, or what a whole package says."""

    most: int = 100_000
    named: int = MANY
    compiles: bool = True
    fails: str = r'^\{.*"Action":"fail","Package":"([^"]+)","Test":"([^"]+)"'
    unbuilt: str = r"\[(build|setup) failed\]|\"build-fail\""
    total: int = 0  # probes

    @cached_property
    def packages(self) -> dict[Path, str]:
        """The folder of each package, and how the others import it."""
        done = subprocess.run(
            ["go", "list", "-e", "-f", "{{.Dir}}\t{{.ImportPath}}", "./..."],
            cwd=self.directory, capture_output=True, text=True, check=False,
        )  # fmt: skip
        rows = (line.split("\t") for line in done.stdout.splitlines() if "\t" in line)
        return {
            Path(folder).resolve().relative_to(self.root.resolve()): name for folder, name in rows
        }

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        flags, chosen = _split(self.args)
        where = chosen or ["./..."]
        if units is not None:
            where = sorted({unit.split(" ")[0] for unit in units})
            names = sorted({unit.partition(" ")[2] for unit in units})
            if names[0] and len(names) <= MANY and not any(f.startswith("-run") for f in flags):
                flags.append(f"-run=^({'|'.join(names)})$")
        fail = ["-failfast"] if stop else []
        return [["go", "test", "-json", "-count=1", f"-p={workers}", *fail, *flags, *where]]

    def ending(self, seconds: int) -> list[str]:
        mine = any(re.match(r"--?(timeout|args)\b", arg) for arg in self.args)
        return [] if mine else [f"-timeout={seconds}s"]

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = []
        for line in log.splitlines():
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            status = {"pass": "passed", "fail": "failed", "skip": "skipped"}.get(
                event.get("Action", "")
            )
            if status and (package := event.get("Package")):
                # The word of the whole package counts, too: something can go wrong between tests.
                test = event.get("Test", "(package)")
                seconds = 0.0 if "/" in test or "Test" not in event else event.get("Elapsed", 0.0)
                unit = f"{package} {test.split('/')[0]}" if "Test" in event else package
                cases.append(Case(unit, test, status, seconds, package))
        return cases

    def covers(self, path: Path, units: Iterable[str]) -> bool:
        return self.packages.get(path.parent.relative_to(self.root)) in {
            unit.split(" ")[0] for unit in units
        }

    def traces(self, parts: CodePieces) -> bool:
        return (
            parts.language is GO
            and parts.file.path.is_relative_to(self.directory)
            and bool(self._module)
        )

    @cached_property
    def _module(self) -> str:
        """How to import the package with the probe."""
        text = (self.directory / "go.mod").read_text("utf-8", "replace")
        found = re.search(r"^module\s+[\"`]?([^\s\"`]+)", text, re.MULTILINE)
        return f"{found[1]}/zvprobe" if found else ""

    def _with_probe(self, source: str, texts: dict[tuple[int, int], str]) -> str:
        for node in GO.parse(source, ".go").named_children:
            if node.type == "package_clause":
                row, column = node.end_point
                texts[row + 1, column] = f'; import "{self._module}"'
        return insert(source, texts)

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        self.total = max(self.total, first + len(parts.probes))
        call = "zvprobe.Hit"
        texts = {(p.line, p.column): f"{call}({first + n});" for n, p in enumerate(parts.probes)}
        return self._with_probe(parts.file.source, dict(around(texts)))

    def asks(self, parts: CodePieces) -> str:
        return "zvprobe.On(%d)"

    def helpers(self, files: Iterable[CodePieces]) -> dict[Path, str]:
        found = {
            self.directory / "zvprobe/zvprobe.go": _PROBE.format(
                total=self.total, switches=MANY_SWITCHES
            )
        }
        for folder in self.packages:
            for path in (self.root / folder).glob("*_test.go"):
                source = path.read_text("utf-8", "replace")
                texts = {}
                for node in GO.parse(source, ".go").named_children:
                    name = node.child_by_field_name("name")
                    body = node.child_by_field_name("body")
                    if node.type != "function_declaration" or name is None or body is None:
                        continue
                    text = _text(name)
                    given = _parameter(node)
                    if _TEST.fullmatch(text) and given is not None:
                        row, column = body.start_point
                        begin = f'zvprobe.Begin("{text}")'
                        # The end comes after that of parallel subtests.
                        texts[row + 1, column + 1] = (
                            f"{given}.Cleanup({begin});" if given else f"defer {begin}();"
                        )
                if texts:
                    found[path] = self._with_probe(source, texts)
        return found

    def unit_of(self, place: Path, key: str) -> str | None:
        where, _, test = key.partition("\t")
        folder = Path(where).resolve()
        if not folder.is_relative_to(place):
            return None
        package = self.packages.get(folder.relative_to(place))
        return f"{package} {test or ANY}" if package else None


def _parameter(function: Node) -> str | None:
    """The name of its `t *testing.T`, if it has one. Nothing for what is not a test."""
    parameters = _text(function.child_by_field_name("parameters"))
    found = re.fullmatch(r"\(\s*((\w+)?\s*\*\s*(\w+\.)?[TF]\s*,?\s*)?\)", parameters)
    if found is None:  # `TestMain(m *testing.M)`, or something that helps the tests
        return None
    return found[2] if found[2] and found[2] != "_" else ""


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node is not None else ""


def _split(args: Sequence[str]) -> tuple[list[str], list[str]]:
    """Options, and packages."""
    packages = [arg for arg in args if re.match(r"\.{1,3}(/|$)", arg)]
    return [arg for arg in args if arg not in packages], packages


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    modules = {folder for path in files if (folder := nearest(path, root, "go.mod"))}
    tags = [arg for arg in args if arg.startswith(("-tags", "-mod"))]
    errors = r"^(?:vet: )?(\S+?\.go):\d+(?::\d+)?: (.*)$"
    return [
        GoTool(
            root, module, list(args), name="go test",
            checks=[
                [
                    Check("go vet", ("go", "vet", "-atomic", *tags, "./..."), True, errors),
                    Check("go build", ("go", "build", *tags, "./..."), True, errors),
                ]
            ],
        )
        for module in sorted(modules)
    ]  # fmt: skip
