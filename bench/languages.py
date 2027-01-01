"""Like run.py, for the languages that are not Python: `python bench/languages.py [project ...]`.

A random sample of commits from each project is judged against its parent, and the lines found
are taken out for good. Then the project is built and its tests run with its own tools, without
Zavorra: it must build as before, and every test that passed must pass.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree

from run import HERE, LARGEST, RESULTS, SINCE, SMALLEST, WORK, run
from zavorra.changes import is_test_file, read_change
from zavorra.judge import judges
from zavorra.languages.grammar import LANGUAGES

NAMES = {"csharp": "C#"}
MINUTES = 12


def suffixes_of(language: str) -> tuple[str, ...]:
    name = NAMES.get(language, language).lower()
    return next(each.suffixes for each in LANGUAGES if each.name.lower() == name)


def commits(repository: Path, language: str) -> list[str]:
    log = run(
        "git", "log", "--no-merges", "--min-parents=1", f"--since={SINCE}",
        "--format=%x01%H%x02", "--name-only", cwd=repository,
    ).stdout  # fmt: skip
    suffixes = suffixes_of(language)
    found = []
    for entry in log.split("\x01")[1:]:
        sha, names = entry.split("\x02")
        code = [name for name in names.split("\n") if name.endswith(suffixes)]
        source = [name for name in code if not is_test_file(name)]
        # Rust keeps the tests of a file in the file.
        tested = language == "rust" or any(is_test_file(name) for name in names.split("\n"))
        if source and tested:
            found.append(sha)
    return found


def shell(tree: Path, command: str, out: Path | None = None) -> tuple[int, str]:
    if out is not None:
        command = command.replace("$OUT", str(out))
    try:
        done = run("bash", "-c", command, cwd=tree, timeout=900)
    except subprocess.TimeoutExpired:
        return -1, ""
    return done.returncode, done.stdout + done.stderr


def passing(tree: Path, spec: dict[str, str]) -> set[str]:
    """The tests that pass, as the project's own tool tells it."""
    out = tree.parent / f"{tree.name}.report"
    for old in [out, *tree.glob("**/target/surefire-reports/*.xml")]:
        old.unlink(missing_ok=True)
    code, log = shell(tree, spec["test"], out)
    reports = [out] if out.exists() else sorted(tree.glob("**/target/surefire-reports/*.xml"))
    found: set[str] = set()
    for report in reports:
        text = report.read_text(encoding="utf-8", errors="replace")
        if text.lstrip().startswith("<"):
            root = ElementTree.fromstring(text)
            for case in root.iter("testcase"):
                if not any(part.tag in {"failure", "error", "skipped"} for part in case):
                    found.add(f"{case.get('classname')}::{case.get('name')}")
            for case in root.iter():
                if case.tag.endswith("}UnitTestResult") and case.get("outcome") == "Passed":
                    found.add(str(case.get("testName")))
        else:
            told = json.loads(text)
            for file in told.get("testResults", ()):
                for case in file["assertionResults"]:
                    if case["status"] == "passed":
                        found.add(f"{Path(file['name']).name}::{case['fullName']}")
            for case in told.get("examples", ()):
                if case["status"] == "passed":
                    found.add(case["full_description"])
    if not reports:
        for line in log.splitlines():
            if line.startswith('{"') and '"Action":"pass"' in line:
                event = json.loads(line)
                found.add(f"{event.get('Package')} {event.get('Test', '')}")
            elif match := re.match(r"test (.*) \.\.\. ok$|(.*) = \d+\.\d+ s = \.$", line):
                found.add(match[1] or match[2])
    if code == 0:
        found.add("(everything)")
    place = str(tree)
    return {name.replace(place, "") for name in found}


def measure(name: str, spec: dict[str, str], sha: str) -> dict[str, object]:
    record: dict[str, object] = {"project": name, "language": spec["language"], "commit": sha}
    tree = WORK / "trees" / f"{name}-{sha[:10]}"
    repository = WORK / name
    try:
        run("git", "worktree", "add", "-f", "--detach", tree, sha, cwd=repository)
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        found = judges(
            read_change(tree, "HEAD^"), tree, python=None, args=[], jobs=1, examples=False,
            only=[spec["language"]], command=None, say=lambda text: None,
        )  # fmt: skip
        judged = sum(len(parts.judged) for judge in found for parts in judge.files)
        if not SMALLEST <= judged <= LARGEST:
            return {**record, "skipped": f"{judged} lines"}
        if "setup" in spec:
            code, log = shell(tree, spec["setup"])
            if code:
                return {**record, "skipped": "setup: " + log[-300:]}
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        before = passing(tree, spec)
        if len(before) < 2:
            return {**record, "skipped": "no test passes"}
        builds = "build" in spec and shell(tree, spec["build"])[0] == 0
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        started = time.monotonic()
        done = run(
            sys.executable, "-m", "zavorra", "--base", "HEAD^", "--json", "--apply",
            "--only", spec["language"], f"--minutes={MINUTES}",
            f"-j{os.environ.get('ZAVORRA_JOBS', '2')}", cwd=tree, timeout=60 * MINUTES * 3,
        )  # fmt: skip
        record["seconds"] = round(time.monotonic() - started, 1)
        if done.returncode:
            return {**record, "skipped": "zavorra: " + done.stderr[-600:]}
        record |= json.loads(done.stdout)
        if not record["judged_lines"]:
            return {**record, "skipped": "0 lines"}
        record["notes"] = [
            x for x in done.stderr.splitlines()
            if re.search("not judged|left out|not used|could not|cannot|: the code only", x)
        ]  # fmt: skip
        record["diff"] = run("git", "diff", cwd=tree).stdout
        broken = before - passing(tree, spec)
        if broken:  # one that fails now and then gets a second chance
            broken -= passing(tree, spec)
        if builds and shell(tree, spec["build"])[0]:
            broken.add("(build)")
        if broken:  # is it so with nothing removed, too?
            run("git", "checkout", "-q", "-f", sha, cwd=tree)
            broken &= passing(tree, spec) | {"(build)"}
        record["broken"] = sorted(broken)
        return record
    except subprocess.TimeoutExpired:
        return {**record, "skipped": "timeout"}
    finally:
        if "ZAVORRA_KEEP" not in os.environ:
            run("git", "worktree", "remove", "-f", "-f", tree, cwd=repository)


def sample(name: str, spec: dict[str, str], n: int) -> None:
    if not (WORK / name).exists():
        run("git", "clone", "-q", "--filter=blob:none", spec["url"], name, cwd=WORK)
    shas = commits(WORK / name, spec["language"])
    random.Random(f"zavorra {name}").shuffle(shas)
    path = RESULTS / "languages" / f"{name}.jsonl"
    known = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    done = {record["commit"] for record in known}
    found = sum("skipped" not in record for record in known)
    for sha in shas:
        if found >= n:
            return
        if sha in done:
            continue
        try:
            record = measure(name, spec, sha)
        except Exception as error:
            record = {"project": name, "commit": sha, "skipped": f"{type(error).__name__}: {error}"}
        found += "skipped" not in record
        with path.open("a") as f:
            f.write(json.dumps(record) + "\n")
        told = record.get("skipped") or (
            f"{record['unneeded_lines']} of {record['judged_lines']} lines, "
            f"{record['seconds']}s, broken: {record['broken']}"
        )
        print(name, sha[:10], str(told)[-400:], flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*")
    parser.add_argument("--per-project", type=int, default=5)
    parser.add_argument("--parallel", type=int, default=2)
    options = parser.parse_args()
    (WORK / "trees").mkdir(exist_ok=True, parents=True)
    (RESULTS / "languages").mkdir(exist_ok=True, parents=True)
    projects = tomllib.loads((HERE / "languages.toml").read_text())
    with ThreadPoolExecutor(options.parallel) as pool:
        names = options.projects or list(projects)
        list(pool.map(lambda name: sample(name, projects[name], options.per_project), names))


if __name__ == "__main__":
    main()
