"""Rust, with cargo."""

from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from zavorra.languages.code import CodePieces
from zavorra.languages.grammar import RUST
from zavorra.languages.toolchain import (
    ANY,
    Around,
    Case,
    Check,
    Toolchain,
    insert,
    matches,
    nearest,
    same,
)

_MACRO = re.sub(
    r"\s*\n\s*",
    "",
    """#[allow(unused_macros)] macro_rules! __zvh{($n:expr)=>{{extern crate std as __zvs;
    static C: __zvs::sync::atomic::AtomicUsize=__zvs::sync::atomic::AtomicUsize::new(0);
    static T: __zvs::sync::atomic::AtomicU64=__zvs::sync::atomic::AtomicU64::new(0);
    static Z: __zvs::sync::atomic::AtomicU8=__zvs::sync::atomic::AtomicU8::new(0);
    static S: __zvs::sync::Mutex<__zvs::vec::Vec<__zvs::string::String>>=
    __zvs::sync::Mutex::new(__zvs::vec::Vec::new());
    let o=__zvs::sync::atomic::Ordering::Relaxed;
    if Z.load(o)==0{
    Z.store(if __zvs::env::var_os("ZAVORRA_HITS").is_some(){1}else{2},o);}
    if Z.load(o)==1{
    let c=C.fetch_add(1,o);
    let now=||__zvs::time::SystemTime::now().duration_since(__zvs::time::UNIX_EPOCH)
    .map_or(0,|d|d.as_micros() as u64);
    if c<100||now()>T.load(o)+1000{
    T.store(now(),o);
    let t=__zvs::thread::current();let t=t.name().unwrap_or_default();
    if let __zvs::result::Result::Ok(mut s)=S.lock(){if !s.iter().any(|x|x==t){
    s.push(__zvs::string::ToString::to_string(t));
    if let __zvs::option::Option::Some(d)=__zvs::env::var_os("ZAVORRA_HITS"){
    let p=__zvs::path::Path::new(&d).join(__zvs::format!("{}",__zvs::process::id()));
    if let __zvs::result::Result::Ok(mut f)=__zvs::fs::OpenOptions::new()
    .create(true).append(true).open(p){
    let _=__zvs::io::Write::write_all(&mut f,__zvs::format!("{}\\t{}\\t{}\\n",$n,
    __zvs::env::args().next().unwrap_or_default(),t).as_bytes());}}}}}}}}} """,
)
# Whether a statement is there: 1 when it is, 2 when not, and 0 until somebody has looked.
_SWITCH = re.sub(
    r"\s*\n\s*",
    "",
    """#[allow(unused_macros)] macro_rules! __zvo{($n:expr)=>{{extern crate std as __zvs;
    static O: __zvs::sync::atomic::AtomicU8=__zvs::sync::atomic::AtomicU8::new(0);
    let o=__zvs::sync::atomic::Ordering::Relaxed;
    if O.load(o)==0{
    let v=__zvs::env::var("ZAVORRA_OFF").unwrap_or_default();
    let n=__zvs::string::ToString::to_string(&$n);
    O.store(if v.split(',').any(|x|x==n){2}else{1},o);}
    O.load(o)==1}}} """,
)
MANY = 200  # tests to name one by one
_RUNNING = re.compile(r"^\s+Running (?:(unittests) )?(\S+) \((\S+)\)$")
_DOCS = re.compile(r"^\s+Doc-tests (\S+)$")
_TEST = re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored)\b")


@dataclass(eq=False)
class Cargo(Toolchain):
    """A unit is a test of a target, `package:test=name path::to::test`, or all doc-tests."""

    most: int = 100_000
    named: int = MANY
    compiles: bool = True
    starts: str = r"^\s+(Running|Doc-tests) "
    fails: str = r"^test ()(?!.* \(line \d+\))(.+?)(?: - should panic)? \.\.\. FAILED"
    unbuilt: str = r"^error: could not compile"
    programs: dict[str, str] = field(default_factory=dict)  # a test program -> its unit
    versions: dict[str, str] = field(default_factory=dict)  # of the packages

    def environment(self) -> dict[str, str]:
        return {
            "CARGO_TARGET_DIR": "target",
            "CARGO_TERM_COLOR": "never",
            "CARGO_PROFILE_DEV_DEBUG": "line-tables-only",  # much less to link
            "CARGO_PROFILE_TEST_DEBUG": "line-tables-only",
        }

    @cached_property
    def targets(self) -> dict[tuple[str, str], str]:
        """The unit of each target, by its name and its file in its package."""
        done = subprocess.run(
            ["cargo", "metadata", "--no-deps", "--format-version=1"],
            cwd=self.directory, capture_output=True, text=True, check=False,
        )  # fmt: skip
        found: dict[tuple[str, str], str] = {}
        try:
            packages = json.loads(done.stdout)["packages"]
        except (ValueError, KeyError):
            return {}
        for package in packages:
            folder = Path(package["manifest_path"]).parent
            self.versions[package["name"]] = package["version"]
            for target in package["targets"]:
                kind = "lib" if "lib" in "".join(target["kind"]) else target["kind"][0]
                kind = "lib" if kind == "proc-macro" else kind
                name = "" if kind == "lib" else f"={target['name']}"
                source = Path(target["src_path"])
                where = source.relative_to(folder) if source.is_relative_to(folder) else source
                key = (target["name"].replace("-", "_"), where.as_posix())
                found[key] = f"{package['name']}:{kind}{name}" if key not in found else ""
        return found

    def commands(
        self, place: Path, report: Path, units: Sequence[str] | None, stop: bool, workers: int
    ) -> list[list[str]]:
        start = ["cargo", "test", *([] if stop else ["--no-fail-fast"])]
        split = self.args.index("--") if "--" in self.args else len(self.args)
        options, rest = self.args[:split], self.args[split:]
        if units is None:
            return [[*start, *([] if _chooses(options) else ["--workspace"]), *options, *rest]]
        packages: dict[tuple[str, bool], dict[str, list[str]]] = defaultdict(dict)
        tests: dict[tuple[str, bool], set[str]] = defaultdict(set)
        for unit in units:
            target, _, test = unit.partition(" ")
            package, _, kind = target.partition(":")
            kind, _, name = kind.partition("=")
            packages[package, kind == "doc"][target] = [f"--{kind}", *([name] if name else [])]
            tests[package, kind == "doc"].add(test)
        found = []
        for key, targets in packages.items():
            some = sorted(tests[key]) if "" not in tests[key] and len(tests[key]) <= MANY else []
            only = ["--", "--exact", *some, *rest[1:]] if some else rest
            flags = [flag for target in targets.values() for flag in target]
            package = key[0]
            if package in self.versions:  # it can need another version of itself
                package += f"@{self.versions[package]}"
            found.append([*start, "-p", package, *flags, *options, *only])
        return found

    def read(self, place: Path, report: Path, log: str) -> list[Case]:
        cases = []
        unit = ""
        for line in log.splitlines():
            if running := _RUNNING.match(line):
                program = Path(running[3]).name
                name = program.rsplit("-", 1)[0].replace("-", "_")
                unit = self.targets.get((name, running[2]), "")
                self.programs[program] = unit
            elif docs := _DOCS.match(line):
                package = next(
                    (u.split(":")[0] for (n, _), u in self.targets.items()
                     if n == docs[1].replace("-", "_") and u.endswith(":lib")), ""
                )  # fmt: skip
                unit = f"{package}:doc" if package else ""
            elif test := _TEST.match(line):
                status = {"ok": "passed", "FAILED": "failed"}.get(test[2], "skipped")
                name = test[1]
                if unit.endswith(":doc"):  # with the line it is on, which can change
                    cases.append(Case(unit, re.sub(r" \(line \d+\)", "", name), status))
                    continue
                name = name.removesuffix(" - should panic")
                cases.append(Case(f"{unit} {name}", name, status, group=unit))
        return cases

    def traces(self, parts: CodePieces) -> bool:
        return parts.language is RUST and parts.file.path.is_relative_to(self.directory)

    def asks(self, parts: CodePieces) -> str:
        return "__zvo!(%d)"

    def instrument(self, parts: CodePieces, first: int, around: Around = same) -> str:
        texts = {(p.line, p.column): f"__zvh!({first + n});" for n, p in enumerate(parts.probes)}
        texts = dict(around(texts))
        for node in parts.root.named_children:
            if node.type != "inner_attribute_item" and "comment" not in node.type:
                place = (node.start_point[0] + 1, node.start_point[1])
                texts[place] = _MACRO + _SWITCH + texts.get(place, "")
                break
        return insert(parts.file.source, texts)

    def unit_of(self, place: Path, key: str) -> str | None:
        program, _, thread = key.partition("\t")
        unit = self.programs.get(Path(program).name)
        return f"{unit} {thread or ANY}" if unit else None


def _chooses(options: Sequence[str]) -> bool:
    return any(option in {"-p", "--package", "--manifest-path", "--all"} for option in options)


def find_tools(root: Path, files: Iterable[Path], args: Sequence[str]) -> list[Toolchain]:
    found = set()
    for path in files:
        package = nearest(path, root, "Cargo.toml")
        for folder in package.parents if package else ():
            if matches(r"^\s*\[workspace\]", folder / "Cargo.toml"):
                package = folder
                break
            if folder == root:
                break
        if package is not None:
            found.add(package)
    features = [arg for arg in args if re.match(r"--(all-)?features|--no-default-features", arg)]
    check = ("cargo", "check", "--workspace", "--all-targets", *features)
    return [
        Cargo(
            root, folder, list(args), name="cargo test", skip=frozenset({"target"}),
            checks=[[Check("cargo check", check, True, r"^error(?:\[E\d+\])?: .*$")]],
            seeds=("target",),
        )
        for folder in sorted(found)
    ]  # fmt: skip
