"""Turn the raw results into `results/REPORT.md`: `python bench/report.py`."""

from __future__ import annotations

import json
import random
import re
import subprocess
import tomllib
from collections import defaultdict
from pathlib import Path
from statistics import median

from run import WORK

HERE = Path(__file__).parent
NAMES = {"agent": "Signed by an agent", "unsigned": "Not signed"}


def share(records: list[dict]) -> float:
    return 100 * sum(r["unneeded_lines"] for r in records) / sum(r["judged_lines"] for r in records)


def interval(records: list[dict], rounds: int = 5000) -> tuple[float, float]:
    """95% bootstrap interval of the share, drawing whole commits."""
    draw = random.Random(0)
    shares = sorted(share(draw.choices(records, k=len(records))) for _ in range(rounds))
    return shares[round(rounds * 0.025)], shares[round(rounds * 0.975)]


def is_performance(record: dict) -> bool:
    """Code that is there for speed: no test is meant to notice it."""
    return bool(re.match(r"(perf|speed|optimi[sz]e|faster)\b", record["subject"], re.IGNORECASE))


def subject(name: str, commit: str) -> str:
    command = ["git", "log", "-1", "--format=%s", commit]
    return subprocess.run(command, cwd=WORK / name, capture_output=True, text=True).stdout.strip()


def main() -> None:
    projects = tomllib.loads((HERE / "projects.toml").read_text())
    groups: dict[str, list[dict]] = defaultdict(list)
    skipped: dict[str, int] = defaultdict(int)
    for path in sorted((HERE / "results").glob("*.jsonl")):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            if "skipped" not in record:
                record["subject"] = subject(record["project"], record["commit"])
                groups[record["group"]].append(record)
            elif not record["skipped"].endswith(" lines"):
                skipped[record["skipped"].split(":")[0]] += 1
    everything = [r for records in groups.values() for r in records]
    out = [
        "# Results",
        "",
        "Written by `bench/report.py` from the `.jsonl` files next to it.",
        "",
        "| Commits | Number | Added lines judged | Can go | 95% interval | Median commit |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    rows = [(NAMES[group], records) for group, records in sorted(groups.items())]
    rows += [
        (f"{name}, without performance work", [r for r in records if not is_performance(r)])
        for name, records in rows
    ]
    rows.append(("Without commits where a test failed before", [r for r in everything if not (
        re.search(r"\d+ failed", r["silent"]))]))  # fmt: skip
    new = {name for name, spec in projects.items() if spec.get("new")}
    rows += [
        ("Projects some rules were written on", [r for r in everything if r["project"] not in new]),
        ("New projects", [r for r in everything if r["project"] in new]),
    ]
    for name, records in rows:
        low, high = interval(records)
        judged = sum(r["judged_lines"] for r in records)
        middle = median(r["percent"] for r in records)
        out.append(
            f"| {name} | {len(records)} | {judged} | {share(records):.1f}% "
            f"| {low:.0f}% to {high:.0f}% | {middle:.0f}% |"
        )
    reasons: dict[str, int] = defaultdict(int)
    for record in everything:
        for finding in record["findings"]:
            reasons[finding["reason"]] += finding["lines"]
    broken = [r for r in everything if r["broken"]]
    out += [
        "",
        f"Commits where a test failed with the lines gone: {len(broken)} of {len(everything)}.",
        f"Median time: {median(r['seconds'] for r in everything):.0f}s, "
        f"{median(r['runs'] for r in everything):.0f} test runs. "
        f"Longest: {max(r['seconds'] for r in everything) / 60:.0f} min.",
        "Commits left out: "
        + (", ".join(f"{n} ({reason})" for reason, n in sorted(skipped.items())) or "none")
        + ".",
        "",
        "| Why | Lines |",
        "| --- | --- |",
        *(f"| {reason} | {n} |" for reason, n in sorted(reasons.items(), key=lambda x: -x[1])),
        "",
        "| Project | Commit | Signed | Judged | Can go | Tests | Seconds |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in sorted(everything, key=lambda r: (r["project"], r["group"], r["commit"])):
        link = f"[{r['commit'][:10]}]({projects[r['project']]['url']}/commit/{r['commit']})"
        signed = "yes" if r["group"] == "agent" else "no"
        out.append(
            f"| {r['project']} | {link} | {signed} | {r['judged_lines']} "
            f"| {r['unneeded_lines']} | {r['tests']} | {r['seconds']:.0f} |"
        )
    (HERE / "results/REPORT.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[:32]))


if __name__ == "__main__":
    main()
