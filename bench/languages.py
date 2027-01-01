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
import signal
import subprocess
import sys
import time
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from typing import Any
from xml.etree import ElementTree

from run import HERE, LARGEST, RESULTS, SMALLEST, WORK, environment, run
from zavorra.changes import is_test_file, read_change
from zavorra.judge import judges
from zavorra.languages.grammar import LANGUAGES

NAMES = {"csharp": "C#"}
MINUTES = 12
SINCE = "2024-01-01"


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
    with subprocess.Popen(
        ["bash", "-c", command], cwd=tree, env=environment(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
        start_new_session=True,
    ) as process:  # fmt: skip
        try:
            log = process.communicate(timeout=900)[0]
        except subprocess.TimeoutExpired:  # express, now and then: its report is there already
            os.killpg(process.pid, signal.SIGKILL)
            return -1, ""
    return process.returncode, log


def passing(tree: Path, spec: dict[str, str]) -> set[str]:
    return results(tree, spec)[0]


def results(tree: Path, spec: dict[str, str]) -> tuple[set[str], int]:
    """The tests that pass and how many do not, as the project's own tool tells it."""
    out = tree.parent / f"{tree.name}.report"
    for old in [out, *tree.glob("**/target/surefire-reports/*.xml")]:
        old.unlink(missing_ok=True)
    code, log = shell(tree, spec["test"], out)
    reports = [out] if out.exists() else sorted(tree.glob("**/target/surefire-reports/*.xml"))
    found: set[str] = set()
    failed = 0
    for report in reports:
        text = report.read_text(encoding="utf-8-sig", errors="replace")
        if text.lstrip().startswith("<"):
            root = ElementTree.fromstring(text)
            failed += len([*root.iter("failure"), *root.iter("error")])
            for case in root.iter("testcase"):
                if not any(part.tag in {"failure", "error", "skipped"} for part in case):
                    found.add(f"{case.get('classname')}::{case.get('name')}")
            for case in root.iter():
                if case.tag.endswith("}UnitTestResult") and case.get("outcome") == "Passed":
                    found.add(str(case.get("testName")))
                failed += case.get("outcome") == "Failed" and "testName" in case.attrib
        elif text.strip():
            told = json.loads(text)
            for file in told.get("testResults", ()):
                for case in file["assertionResults"]:
                    if case["status"] == "passed":
                        found.add(f"{Path(file['name']).name}::{case['fullName']}")
                    failed += case["status"] == "failed"
            for case in told.get("examples", ()):
                if case["status"] == "passed":
                    found.add(case["full_description"])
                failed += case["status"] == "failed"
    if not reports:
        for line in log.splitlines():
            if line.startswith('{"') and '"Action":"pass"' in line:
                event = json.loads(line)
                found.add(f"{event.get('Package')} {event.get('Test', '')}")
            elif match := re.match(r"test (.*) \.\.\. ok$|(.*) = \d+\.\d+ s = \.$", line):
                found.add(re.sub(r" \(line \d+\)", "", match[1] or match[2]))
            failed += bool(re.match(r"test .* \.\.\. FAILED$|.* = \d+\.\d+ s = [FE]$", line))
            failed += line.startswith('{"') and '"Action":"fail"' in line
    if code == 0:
        found.add("(everything)")
    place = str(tree)
    return {name.replace(place, "") for name in found}, failed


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
        before, failed = results(tree, spec)
        if len(before) < 2:
            return {**record, "skipped": "no test passes"}
        if failed > len(before) / 4:  # an old commit with a new compiler, for example
            return {**record, "skipped": "many tests fail"}
        builds = "build" in spec and shell(tree, spec["build"])[0] == 0
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        started = time.monotonic()
        done = run(
            sys.executable, "-m", "zavorra", "--fresh", "--base", "HEAD^", "--json", "--apply",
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
    unusable = sum(not record.get("skipped", " lines").endswith(" lines") for record in known)
    for sha in shas:
        if found >= n or unusable >= UNUSABLE:
            return
        if sha in done:
            continue
        try:
            record = measure(name, spec, sha)
        except Exception as error:
            record = {"project": name, "commit": sha, "skipped": f"{type(error).__name__}: {error}"}
        found += "skipped" not in record
        unusable += not str(record.get("skipped", " lines")).endswith(" lines")
        with path.open("a") as f:
            f.write(json.dumps(record) + "\n")
        told = record.get("skipped") or (
            f"{record['unneeded_lines']} of {record['judged_lines']} lines, "
            f"{record['seconds']}s, broken: {record['broken']}"
        )
        print(name, sha[:10], str(told)[-400:], flush=True)


UNUSABLE = 8  # commits whose tests do not run here, before the next project
LABELS = {"csharp": "C#", "php": "PHP", "javascript": "JavaScript", "typescript": "TypeScript"}


WHY = {  # in what Zavorra said -> in the report
    "no test runs anything": "no test runs the files",
    "would fail": "tests that fail now and then",
    "[ERROR]": "the build fails",
}


def why(skipped: str) -> str:
    known = [reason for part, reason in WHY.items() if part in skipped]
    return known[0] if known else skipped.split(":")[0].split("\n")[0][:60]


def report(projects: dict[str, dict[str, str]]) -> str:
    """`results/LANGUAGES.md`, from the raw results."""
    records = [
        record
        for name in projects
        if (path := RESULTS / "languages" / f"{name}.jsonl").exists()
        for line in path.read_text().splitlines()
        if not (record := json.loads(line)).get("skipped", "").endswith(" lines")
    ]
    done = [record for record in records if "skipped" not in record]
    new = [record for record in done if "new" in projects[record["project"]]]

    def row(name: str, some: list[dict[str, Any]]) -> str:
        judged, gone = (sum(r[key] for r in some) for key in ("judged_lines", "unneeded_lines"))
        seconds = [r["seconds"] for r in some]
        return (
            f"| {name} | {len({r['project'] for r in some})} | {len(some)} "
            f"| {sum(bool(r['broken']) for r in some)} | {judged} | {gone} "
            f"({100 * gone / judged:.0f}%) | {median(seconds):.0f} s | {max(seconds):.0f} s |"
        )

    out = [
        "# Results in other languages",
        "",
        "Written by `bench/languages.py --report` from the `.jsonl` files in `languages/`.",
        "",
    ]

    def table(some: list[dict[str, Any]]) -> list[str]:
        rows = [
            "| | Projects | Commits | Broken | Lines judged | Can go | Median time | Longest |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for language in dict.fromkeys(spec["language"] for spec in projects.values()):
            if one := [record for record in some if record["language"] == language]:
                rows.append(row(LABELS.get(language, language.capitalize()), one))
        return [*rows, row("**All**", some), ""]

    out += table([record for record in done if record not in new])
    if new:
        out += ["On projects it had never seen:", "", *table(new)]
    left_out = Counter(why(r["skipped"]) for r in records if r not in done)
    if left_out:
        told = ", ".join(f"{reason} ({times})" for reason, times in left_out.most_common())
        out += [f"Commits left out, as they are in our environment: {told}.", ""]
    out += [
        "| Project | Commit | Judged | Can go | Tests | Seconds | Complete |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    out += [
        f"| {r['project']} | [{r['commit'][:10]}]({projects[r['project']]['url']}/commit/"
        f"{r['commit']}) | {r['judged_lines']} | {r['unneeded_lines']} | {r['tests']} "
        f"| {r['seconds']:.0f} | {'yes' if r['complete'] else 'no'} |"
        for r in done
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*")
    parser.add_argument("--per-project", type=int, default=5)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--report", action="store_true", help="write results/LANGUAGES.md")
    options = parser.parse_args()
    if options.report:
        projects = tomllib.loads((HERE / "languages.toml").read_text())
        (RESULTS / "LANGUAGES.md").write_text(report(projects))
        return
    (WORK / "trees").mkdir(exist_ok=True, parents=True)
    (RESULTS / "languages").mkdir(exist_ok=True, parents=True)
    projects = tomllib.loads((HERE / "languages.toml").read_text())
    with ThreadPoolExecutor(options.parallel) as pool:
        names = options.projects or list(projects)
        list(pool.map(lambda name: sample(name, projects[name], options.per_project), names))


if __name__ == "__main__":
    main()
