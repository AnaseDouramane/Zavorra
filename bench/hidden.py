"""How much can the list be trusted? `python bench/hidden.py [--per-project N] [project ...]`.

For the commits in the results: half of the tests are hidden, and Zavorra looks for the lines
that the other half does not need. Then each finding is taken out on its own, and the hidden
tests run. When one fails, those lines were needed, and only the tests to see it were missing.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import random
import threading
import tomllib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import HERE, JOBS, RESULTS, WORK, Skipped, check_out, run
from zavorra.changes import read_change
from zavorra.effects import find_effects, find_unused
from zavorra.judge import split
from zavorra.mentions import Mentions
from zavorra.pieces import FilePieces
from zavorra.runner import Baseline, Runner
from zavorra.search import Search

OUT = RESULTS / "hidden/findings.jsonl"


def judge(tree: Path, runner: Runner) -> tuple[list[FilePieces], Baseline, Search]:
    change = read_change(tree, "HEAD^")
    files = split(change)
    lines = {parts.file.path: parts.judged for parts in files}
    baseline = runner.baseline(lines, change.test_files, lines)
    loaded = baseline.loaded - baseline.test_files
    files = [parts for parts in files if os.path.realpath(parts.file.path) in loaded]
    is_broken = Mentions(change.root, [parts.file for parts in files]).broken
    return files, baseline, Search(files, baseline, runner, JOBS, is_broken=is_broken)


def hide(tree: Path, hidden: frozenset[str]) -> None:
    """Take the hidden tests out of the files: a name that only they use is used by nothing."""
    names: dict[str, set[str]] = defaultdict(set)
    for test in hidden:
        file, _, rest = test.partition("::")
        names[file].add(rest.split("[")[0])

    def visit(body: list[ast.stmt], above: str, wanted: set[str], lines: list[str]) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{above}{node.name}::", wanted, lines)
            elif getattr(node, "name", None) and above + node.name in wanted:
                first = min(n.lineno for n in (node, *node.decorator_list))
                lines[first - 1 : node.end_lineno] = [""] * (node.end_lineno - first + 1)

    for file, wanted in names.items():
        path = tree / file
        if path.suffix == ".py" and path.is_file():
            source = path.read_text(encoding="utf-8")
            lines = source.split("\n")
            visit(ast.parse(source).body, "", wanted, lines)
            path.write_text("\n".join(lines), encoding="utf-8")


def measure(name: str, spec: dict[str, list[str]], sha: str) -> dict[str, object]:
    record: dict[str, object] = {"project": name, "commit": sha}
    tree = WORK / "trees" / f"{name}-{sha[:10]}-hidden"
    args = spec.get("pytest", [])
    half = everything = None
    try:
        python = str(check_out(tree, name, spec, sha))
        half = Runner(tree, python, [*args, "-p", "hidden_plugin"], JOBS)
        files, seen, search = judge(tree, half)
        search.run()
        effects = find_effects(search, half, JOBS)
        everything = Runner(tree, python, args, JOBS)
        _, baseline, whole = judge(tree, everything)
        hidden = baseline.passed - seen.passed
        # Only what has passed without anything gone can say something, wherever it runs.
        everything.prepare({parts.file.path: parts.file.source for parts in files}, 99)
        hide(tree, hidden)
        effects |= find_unused(tree, search.accepted)
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        findings = []
        for piece, effect in effects.items():
            lines = len(piece.deleted & search.files[piece.file].judged)
            tests = whole.reaching(piece) & hidden
            if not lines:
                continue
            alone = search.without([piece])
            if alone is None or everything.failing(alone, search.reaching(piece), stop=True):
                # It goes only with others: do these tests need it when those are gone?
                rest = [other for other in search.accepted if other is not piece]
                without, before = search.without(search.accepted), search.without(rest)
            else:
                without, before = alone, {}
            failing = everything.failing(without or {}, tests, stop=True) if tests else tests
            if failing:  # not by chance, and not because of the others
                failing = everything.failing(without or {}, tests)
                failing -= everything.failing(before or {}, failing)
            findings.append(
                {
                    "file": piece.file.name,
                    "start": piece.start,
                    "end": piece.end,
                    "lines": lines,
                    "effect": effect.kind,
                    "detail": effect.detail,
                    "example": effect.example,
                    "tried": effect.tried,
                    "alone": before == {},
                    "needed": len(failing),
                    "reached": len(tests),
                }
            )
        judged = sum(len(parts.judged) for parts in files)
        return record | {
            "judged_lines": judged, "tests": len(seen.passed), "hidden": len(hidden),
            "findings": findings,
        }  # fmt: skip
    except Skipped as reason:
        return record | {"skipped": str(reason)}
    except Exception as error:
        return record | {"skipped": f"{type(error).__name__}: {error}"[-300:]}
    finally:
        for runner in (half, everything):
            if runner is not None:
                runner.close()
        run("git", "worktree", "remove", "-f", "-f", tree, cwd=WORK / name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*")
    parser.add_argument("--per-project", type=int, default=99)
    parser.add_argument("--parallel", type=int, default=4)
    options = parser.parse_args()
    path = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(HERE) + (os.pathsep + path if path else "")
    projects = tomllib.loads((HERE / "projects.toml").read_text())
    OUT.parent.mkdir(exist_ok=True)
    done = {json.loads(line)["commit"] for line in OUT.read_text().splitlines()} \
        if OUT.exists() else set()  # fmt: skip
    todo = []
    for name in options.projects or projects:
        file = RESULTS / f"{name}.jsonl"
        records = [json.loads(line) for line in file.read_text().splitlines()]
        shas = [record["commit"] for record in records if "skipped" not in record]
        todo += [(name, sha) for sha in shas[: options.per_project] if sha not in done]
    random.Random(1).shuffle(todo)
    lock = threading.Lock()

    def one(job: tuple[str, str]) -> None:
        name, sha = job
        record = measure(name, projects[name], sha)
        with lock:
            with OUT.open("a") as f:
                f.write(json.dumps(record) + "\n")
            needed = sum(bool(f["needed"]) for f in record.get("findings", ()))
            print(
                name, sha[:10],
                record.get("skipped") or f"{len(record['findings'])} findings, {needed} needed",
                flush=True,
            )  # fmt: skip

    with ThreadPoolExecutor(options.parallel) as pool:
        list(pool.map(one, todo))


if __name__ == "__main__":
    main()
