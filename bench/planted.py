"""The same useless code in every language: `python bench/planted.py [project ...]`.

Real commits say how often Zavorra is wrong, and nothing of what it does not find. So here the
change is code that nobody needs, in functions of real projects taken at random: the same eight
kinds in each language. All of it has to go, and what is left has to be the project as it was.
"""

from __future__ import annotations

import argparse
import ast
import itertools
import json
import os
import random
import re
import subprocess
import sys
import time
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from languages import LABELS, MINUTES, shell, suffixes_of
from run import HERE, RESULTS, WORK, check_out, run
from zavorra.changes import is_test_file
from zavorra.languages.grammar import language_of

OUT = RESULTS / "planted.jsonl"
PER_KIND = 2

# What goes into a function, N being a number of its own. Below `---`: a helper that it calls.
# With `{}`: a statement that is there already, and what is put around it.
JAVA = {
    "never read": 'int zvN = "ab".length();\nzvN += 1;',
    "check": 'int zvN = "ab".length();\nif (zvN < 0) {\n  throw new IllegalStateException();\n}',
    "branch": 'int zvN = "ab".length();\nif (zvN > 1) {\n  zvN = 0;\n}',
    "loop": "int zvN = 0;\nfor (int zviN = 0; zviN < 3; zviN++) {\n  zvN += zviN;\n}",
    "catch": 'int zvN = 0;\ntry {\n  zvN = Integer.parseInt("12");\n'
    "} catch (RuntimeException zveN) {\n  zvN = 1;\n}",
    "helper": "int zvN = zvHelpN(2);\n---\nprivate static int zvHelpN(int value) {\n"
    "  if (value > 1) {\n    return value * 2;\n  }\n  return value;\n}",
    "around": 'if ("ab".length() > 1) {\n{}\n}',
    "again": 'String zvN = "ab".trim();\nif (zvN == null) {\n  zvN = "";\n}\nzvN = zvN.trim();',
}
CSHARP = {
    kind: text.replace(".length()", ".Length")
    .replace("IllegalStateException", "System.InvalidOperationException")
    .replace("Integer.parseInt", "int.Parse")
    .replace("RuntimeException zveN", "System.Exception")
    .replace("String zv", "string zv")
    .replace("trim()", "Trim()")
    for kind, text in JAVA.items()
}
JAVASCRIPT = {
    "never read": 'let zvN = "ab".length;\nzvN += 1;',
    "check": 'const zvN = "ab".length;\nif (zvN < 0) {\n  throw new Error("no");\n}',
    "branch": 'let zvN = "ab".length;\nif (zvN > 1) {\n  zvN = 0;\n}',
    "loop": "let zvN = 0;\nfor (let zviN = 0; zviN < 3; zviN++) {\n  zvN += zviN;\n}",
    "catch": 'let zvN = 0;\ntry {\n  zvN = parseInt("12", 10);\n} catch (zveN) {\n  zvN = 1;\n}',
    "helper": "const zvN = zvHelpN(2);\n---\nfunction zvHelpN(value) {\n  if (value > 1) {\n"
    "    return value * 2;\n  }\n  return value;\n}",
    "around": 'if ("ab".length > 1) {\n{}\n}',
    "again": 'let zvN = "ab".trim();\nif (zvN == null) {\n  zvN = "";\n}\nzvN = zvN.trim();',
}
TEMPLATES = {
    "java": JAVA,
    "csharp": CSHARP,
    "javascript": JAVASCRIPT,
    "typescript": {
        kind: text.replace("(value)", "(value: number): number", 1) if kind == "helper" else text
        for kind, text in JAVASCRIPT.items()
    },
    "go": {
        "never read": 'zvN := len("ab")\nzvN += 1',
        "check": 'zvN := len("ab")\nif zvN < 0 {\n\tpanic("no")\n}',
        "branch": 'zvN := len("ab")\nif zvN > 1 {\n\tzvN = 0\n}',
        "loop": "zvN := 0\nfor zviN := 0; zviN < 3; zviN++ {\n\tzvN += zviN\n}",
        "catch": "zvN := 0\ndefer func() {\n\tif zveN := recover(); zveN != nil {\n"
        "\t\tpanic(zveN)\n\t}\n}()\nzvN += 1",
        "helper": "zvN := zvHelpN(2)\nzvN += 1\n---\nfunc zvHelpN(value int) int {\n"
        "\tif value > 1 {\n\t\treturn value * 2\n\t}\n\treturn value\n}",
        "around": 'if len("ab") > 1 {\n{}\n}',
        "again": 'zvN := string([]byte("ab"))\nif zvN == "" {\n\tzvN = "no"\n}\nzvN = zvN + ""',
    },
    "rust": {
        "never read": 'let mut _zvN = "ab".len();\n_zvN += 1;',
        "check": 'let zvN = "ab".len();\nif zvN > 9 {\n    panic!("no");\n}',
        "branch": 'let mut _zvN = "ab".len();\nif _zvN > 1 {\n    _zvN = 0;\n}',
        "loop": "let mut _zvN = 0;\nfor zviN in 0..3 {\n    _zvN += zviN;\n}",
        "catch": 'let mut _zvN = 0;\nmatch "12".parse::<i32>() {\n    Ok(zveN) => _zvN = zveN,\n'
        "    Err(_) => _zvN = 1,\n}",
        "helper": "let _zvN = zv_helpN(2);\n---\nfn zv_helpN(value: i32) -> i32 {\n"
        "    if value > 1 {\n        return value * 2;\n    }\n    value\n}",
        "around": 'if "ab".len() > 1 {\n{}\n}',
        "again": 'let mut _zvN = "ab".trim();\nif _zvN.is_empty() {\n    _zvN = "no";\n}\n'
        "_zvN = _zvN.trim();",
    },
    "php": {
        "never read": "$zvN = strlen('ab');\n$zvN += 1;",
        "check": "$zvN = strlen('ab');\nif ($zvN < 0) {\n    throw new \\LogicException('no');\n}",
        "branch": "$zvN = strlen('ab');\nif ($zvN > 1) {\n    $zvN = 0;\n}",
        "loop": "$zvN = 0;\nfor ($zviN = 0; $zviN < 3; $zviN++) {\n    $zvN += $zviN;\n}",
        "catch": "$zvN = 0;\ntry {\n    $zvN = intdiv(12, 2);\n} catch (\\Throwable $zveN) {\n"
        "    $zvN = 1;\n}",
        "helper": "$zvN = self::zvHelpN(2);\n---\n"
        "private static function zvHelpN(int $value): int\n{\n    if ($value > 1) {\n"
        "        return $value * 2;\n    }\n    return $value;\n}",
        "around": "if (strlen('ab') > 1) {\n{}\n}",
        "again": "$zvN = trim('ab');\nif ($zvN === '') {\n    $zvN = 'no';\n}\n$zvN = trim($zvN);",
    },
    "ruby": {
        "never read": "zvN = 'ab'.length\nzvN += 1",
        "check": "zvN = 'ab'.length\nif zvN < 0\n  raise ArgumentError, 'no'\nend",
        "branch": "zvN = 'ab'.length\nif zvN > 1\n  zvN = 0\nend",
        "loop": "zvN = 0\n3.times do |zviN|\n  zvN += zviN\nend",
        "catch": "zvN = 0\nbegin\n  zvN = Integer('12')\nrescue ArgumentError\n  zvN = 1\nend",
        "helper": "zvN = zv_helpN(2)\n---\ndef zv_helpN(value)\n  return value * 2 if value > 1\n\n"
        "  value\nend",
        "around": "if 'ab'.length > 1\n{}\nend",
        "again": "zvN = 'ab'.strip\nif zvN.nil?\n  zvN = ''\nend\nzvN = zvN.strip",
    },
    "python": {
        "never read": 'zvN = len("ab")\nzvN += 1',
        "check": 'zvN = len("ab")\nif zvN < 0:\n    raise ValueError("no")',
        "branch": 'zvN = len("ab")\nif zvN > 1:\n    zvN = 0',
        "loop": "zvN = 0\nfor zviN in range(3):\n    zvN += zviN",
        "catch": 'zvN = 0\ntry:\n    zvN = int("12")\nexcept ValueError:\n    zvN = 1',
        "helper": "zvN = zv_helpN(2)\n---\ndef zv_helpN(value):\n    if value > 1:\n"
        "        return value * 2\n    return value",
        "around": 'if len("ab") > 1:\n{}',
        "again": 'zvN = "ab".strip()\nif zvN is None:\n    zvN = ""\nzvN = zvN.strip()',
    },
}
KINDS = list(JAVA)
LEAVES = re.compile(r"(return|throw|raise|break|continue|goto|next|panic|super|this|defer|use)\b")
METHODS = {  # what a method has to be in, for another one next to it that it can call
    "java": {"class_body"}, "csharp": {"declaration_list"}, "php": {"declaration_list"},
    "ruby": {"body_statement", "program"},
}  # fmt: skip


@dataclass(frozen=True)
class Place:
    """Before a statement of a function, the second of its body or a later one."""

    file: Path
    line: int  # where new lines go, counted from 0
    last: int  # where that statement ends
    indent: str
    function: int
    after: int | None  # the line after the function, for a method that it calls
    outer: str
    plain: bool  # the statement declares nothing and does not leave: something can go around it


def places(path: Path, language: str) -> Iterator[Place]:
    source = path.read_text(encoding="utf-8")
    lines = source.split("\n")
    if language == "python":
        yield from python_places(path, lines)
        return
    grammar = language_of(path.name)
    assert grammar is not None
    depth, apart = 0, set[int]()  # what an `#if` chooses is not judged
    for number, text in enumerate(lines):
        depth += bool(re.match(r"\s*#if\b", text)) - bool(re.match(r"\s*#endif\b", text))
        if depth:
            apart.add(number)
    functions = grammar.functions
    bodies = grammar.containers | {"block"}
    stack = [grammar.parse(source, path.suffix)]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        body = node.child_by_field_name("body")
        if node.type not in functions or body is None or body.type not in bodies:
            continue
        said = (node.text or b"").decode()
        if re.match(r"(pub(\(\w+\))? )?(const|unsafe|constexpr)\b", said) or "#[cfg" in said:
            continue
        if len(body.named_children) == 1 and body.named_children[0].type == "statement_list":
            body = body.named_children[0]
        items = [child for child in body.named_children if "comment" not in child.type]
        for before, item in itertools.pairwise(items):
            line, last = item.start_point[0], item.end_point[0]
            if not apart.isdisjoint(range(node.start_point[0], node.end_point[0] + 1)):
                continue
            text = (item.text or b"").decode()
            own = lines[line][: item.start_point[1]]
            if (
                own.strip()
                or LEAVES.match((before.text or b"").decode())
                or before.end_point[0] >= line
                or (
                    not lines[line - 1].strip().endswith((";", "}", "end", ")"))
                    and language not in {"ruby", "go", "javascript", "typescript"}
                )
            ):
                continue
            above, top = node.parent, lines[node.start_point[0]]
            wanted: set[str] = METHODS.get(language, set())
            inside = node.type != "singleton_method" and above is not None and above.type in wanted
            outer, after = top[: len(top) - len(top.lstrip())], node.end_point[0] + 1
            if not wanted:  # a function of the file can be anywhere in it
                inside, outer, after = True, "", len(lines)
            plain = item.type in {"expression_statement", "call", "call_expression"}
            yield Place(
                path, line, last, own, node.start_byte, after if inside else None, outer,
                plain and not LEAVES.match(text) and item.next_named_sibling is not None
                and not re.search(r"\bawait\b|\?;$|^\w+!", text)
                and not re.search(r"(?<![=!<>])=(?![=>])|^(Guard|Debug)\b", text),
            )  # fmt: skip


def python_places(path: Path, lines: list[str]) -> Iterator[Place]:
    tree = ast.parse("\n".join(lines))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for before, item in zip(node.body, node.body[1:], strict=False):
            leaves = isinstance(before, ast.Return | ast.Raise | ast.Import | ast.ImportFrom)
            own = lines[item.lineno - 1][: item.col_offset]
            if leaves or own.strip() or hasattr(item, "decorator_list"):
                continue
            assert item.end_lineno is not None
            yield Place(
                path, item.lineno - 1, item.end_lineno - 1, own, node.lineno, len(lines), "",
                isinstance(item, ast.Expr) and isinstance(item.value, ast.Call)
                and item.lineno == item.end_lineno,
            )  # fmt: skip


def plant(tree: Path, language: str, chance: random.Random) -> list[dict[str, Any]]:
    """Put each kind into some functions. Returns what was put where."""
    names = run("git", "ls-files", cwd=tree).stdout.split("\n")
    suffixes = (".py",) if language == "python" else suffixes_of(language)
    skipped = re.compile(
        r"(^|/)(docs?|_?examples?|scripts?|benchmarks?|benches|perf\w*|build|dist|lib/cjs"
        r"|tools|tasks|typecheck|fuzz|website|play\w*)(/|\.)|(^|/)(setup|noxfile|conftest)\.py"
        r"|\.config\.|Parser/Php"
    )
    files = [
        tree / name for name in names
        if name.endswith(suffixes) and not is_test_file(name) and not skipped.search(name)
    ]  # fmt: skip
    found: dict[Path, list[Place]] = defaultdict(list)
    for file in files:
        for place in places(file, language):
            found[file].append(place)
    sizes: Counter[str] = Counter()  # of what the folders at the top have: most is what matters
    for file, some in found.items():
        sizes[top_of(file, tree)] += len(some)
    least = max(sizes.values(), default=0) / 10
    every = [
        place for file, some in found.items() for place in some if sizes[top_of(file, tree)] > least
    ]
    chance.shuffle(every)
    used: set[tuple[Path, int]] = set()
    planted: list[dict[str, Any]] = []
    edits: dict[Path, list[tuple[int, int, str]]] = defaultdict(list)
    for number, kind in enumerate(KINDS * PER_KIND, 1):
        template = re.sub(r"(zv(i|e|Help|_help)?)N", rf"\g<1>{number}", TEMPLATES[language][kind])
        own, _, helper = template.partition("\n---\n")
        for place in every:
            key = (place.file, place.function)
            if (
                key in used
                or (helper and place.after is None)
                or (kind == "around" and not place.plain)
            ):
                continue
            used.add(key)
            break
        else:
            continue
        count = 0
        if kind == "around":
            above, below = own.split("{}")
            edits[place.file].append((place.line, 0, indented(above.strip("\n"), place.indent)))
            inner = "    " if language == "python" else ""
            edits[place.file].append((place.line, place.last + 1 - place.line, inner))
            if below.strip():
                edits[place.file].append(
                    (place.last + 1, 0, indented(below.strip("\n"), place.indent))
                )
            count = 1 + bool(below.strip())
        else:
            edits[place.file].append((place.line, 0, indented(own, place.indent)))
            count = own.count("\n") + 1
        if helper:
            assert place.after is not None
            edits[place.file].append((place.after, 0, "\n" + indented(helper, place.outer)))
            count += sum(bool(line.strip()) for line in helper.split("\n"))
        planted.append({
            "kind": kind, "file": str(place.file.relative_to(tree)), "line": place.line + 1,
            "lines": count,
        })  # fmt: skip
    for file, changes in edits.items():
        lines = file.read_text(encoding="utf-8").split("\n")
        for line, many, text in sorted(changes, key=lambda change: (-change[0], change[1])):
            if many:
                lines[line : line + many] = [
                    f"{text}{old}" if old.strip() else old for old in lines[line : line + many]
                ]
            else:
                lines[line:line] = text.split("\n")
        file.write_text("\n".join(lines), encoding="utf-8")
    return planted


def top_of(file: Path, tree: Path) -> str:
    parts = file.relative_to(tree).parts
    return parts[0] if len(parts) > 1 else ""


def indented(text: str, indent: str) -> str:
    return "\n".join(f"{indent}{line}" if line.strip() else line for line in text.split("\n"))


def code_of(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.strip()]


def left_in(tree: Path, planted: list[dict[str, Any]]) -> dict[str, int]:
    """How many of the lines of each kind are still there."""
    left: dict[str, int] = defaultdict(int)
    diff = run("git", "diff", "-U0", "-w", "--ignore-blank-lines", cwd=tree).stdout
    for file in re.split(r"^diff --git ", diff, flags=re.MULTILINE)[1:]:
        name = re.search(r"^\+\+\+ b/(.*)$", file, re.MULTILINE)
        mine = [each for each in planted if name and each["file"] == name[1] and each["runs"]]
        for hunk in re.finditer(
            r"^@@ -(\d+)(?:,(\d+))? \+.*\n((?:[-+].*\n?)*)", file, re.MULTILINE
        ):
            new = [line for line in hunk[3].split("\n") if re.match(r"\+\s*\S", line)]
            number = re.search(r"zv_?(?:i|e|Help|help)?(\d+)", hunk[3])
            kind = KINDS[(int(number[1]) - 1) % len(KINDS)] if number else "around"
            if mine and new:
                left[kind] += len(new)
    return dict(left)


def measure(name: str, spec: dict[str, Any], sha: str, seed: int) -> dict[str, Any]:
    language = spec.get("language", "python")
    record: dict[str, Any] = {"project": name, "language": language, "commit": sha, "seed": seed}
    tree = WORK / "trees" / f"planted-{name}"
    options = [f"--minutes={MINUTES}", f"-j{os.environ.get('ZAVORRA_JOBS', '2')}"]
    try:
        if language == "python":
            check_out(tree, name, spec, sha)
            options += ["--python", str(tree / ".venv/bin/python"), "--", *spec.get("pytest", [])]
        else:
            if not tree.exists():
                run("git", "worktree", "add", "-f", "--detach", tree, sha, cwd=WORK / name)
                if "setup" in spec and shell(tree, spec["setup"])[0]:
                    return {**record, "skipped": "setup"}
            options[:0] = ["--only", language]
        run("git", "checkout", "-q", "-f", sha, cwd=tree)
        run("git", "clean", "-q", "-f", "-d", "--", ":!.venv", cwd=tree)
        planted = plant(tree, language, random.Random(f"zavorra {name} {seed}"))
        record["planted"] = planted
        record["change"] = run("git", "diff", cwd=tree).stdout
        started = time.monotonic()
        done = run(
            sys.executable, "-m", "zavorra", "--fresh", "--json", "--apply", *options,
            cwd=tree, timeout=60 * MINUTES * 3,
        )  # fmt: skip
        record["seconds"] = round(time.monotonic() - started, 1)
        if done.returncode:
            return {**record, "skipped": "zavorra: " + done.stderr[-900:]}
        told = json.loads(done.stdout)
        for each in planted:
            each["runs"] = each["file"] not in told["not_judged"]
        record |= {key: told[key] for key in ("judged_lines", "unneeded_lines", "tests", "runs")}
        record |= {"complete": told["complete"], "said": done.stderr.splitlines()[-12:]}
        record["left"] = left_in(tree, planted)
        record["rest"] = run("git", "diff", "-w", "--ignore-blank-lines", cwd=tree).stdout
        return record
    except subprocess.TimeoutExpired:
        return {**record, "skipped": "timeout"}


def commit_of(name: str, python: bool) -> str:
    """The first commit of the other benchmark that could be measured."""
    path = RESULTS / f"{name}.jsonl" if python else RESULTS / "languages" / f"{name}.jsonl"
    for line in path.read_text().splitlines():
        record = json.loads(line)
        if "skipped" not in record:
            return str(record["commit"])
    raise SystemExit(f"no commit of {name} was measured before")


def report(records: list[dict[str, Any]]) -> str:
    done = [record for record in records if "skipped" not in record]
    out = [
        "| | Projects | Planted | Found | Left | Median time | Longest | Seconds a run | Runs |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for language in TEMPLATES:
        some = [r for r in done if r["language"] == language]
        if not some:
            continue
        lines = sum(p["lines"] for r in some for p in r["planted"] if p["runs"])
        left = sum(sum(r["left"].values()) for r in some)
        kinds: dict[str, int] = defaultdict(int)
        for record in some:
            for kind, count in record["left"].items():
                kinds[kind] += count
        out.append(
            f"| {LABELS.get(language, language.capitalize())} | {len(some)} | {lines} "
            f"| {100 * (lines - left) / lines:.0f}% "
            f"| {', '.join(f'{kind} {count}' for kind, count in kinds.items()) or '-'} "
            f"| {median(r['seconds'] for r in some):.0f} s "
            f"| {max(r['seconds'] for r in some):.0f} s "
            f"| {median(r['seconds'] / max(1, r['runs']) for r in some):.1f} "
            f"| {median(r['runs'] for r in some):.0f} |"
        )
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--report", action="store_true")
    options = parser.parse_args()
    if options.report:
        print(report([json.loads(line) for line in options.out.read_text().splitlines()]))
        return
    (WORK / "trees").mkdir(exist_ok=True, parents=True)
    others = tomllib.loads((HERE / "languages.toml").read_text())
    python = tomllib.loads((HERE / "projects.toml").read_text())

    def one(name: str) -> None:
        spec = others.get(name) or python[name]
        try:
            record = measure(name, spec, commit_of(name, name in python), options.seed)
        except Exception as error:
            record = {"project": name, "skipped": f"{type(error).__name__}: {error}"}
        with options.out.open("a") as file:
            file.write(json.dumps(record) + "\n")
        told = record.get("skipped") or (
            f"{record['unneeded_lines']} of {record['judged_lines']} lines, "
            f"{record['seconds']}s, {record['runs']} runs, left: {record['left']}"
        )
        print(name, str(told)[-600:], flush=True)

    with ThreadPoolExecutor(options.parallel) as pool:
        list(pool.map(one, options.projects or [*others, *list(python)[:4]]))


if __name__ == "__main__":
    main()
