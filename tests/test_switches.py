# ruff: noqa: E101
"""Statements that can be off: where they are, and what they can tell."""

from __future__ import annotations

import re
from pathlib import Path
from textwrap import dedent

import pytest

from zavorra.changes import read_change
from zavorra.judge import judges
from zavorra.languages.switches import Board, errors_in
from zavorra.languages.toolchain import insert

# Everything after the first line is new. What has a switch is between brackets, and a condition
# that can be made to hold is between question marks.
SAMPLES = {
    "A.java": """
        class A {
          final int size;
          A(int size) {
            this.size = size;
            [log();]
          }
          int f(Object o, int a) {
            int b;
            b = 3;
            [if (?a > 1?) {
              [a += b;]
            }]
            if (!(o instanceof String s)) {
              [return 1;]
            }
            [for (int i = 0; i < 3; i++) {
              [a += s.length();]
            }]
            try {
              return a;
            } catch (RuntimeException e) {
              [log();]
              throw e;
            }
          }
          int g(int a) {
            [if (?a > 1?) {
              [log();]
            } else {[
              int c = a;
              [use(c);]
            ]}]
            int d = switch (a) {
              case 1 -> {
                [log();]
                yield 2;
              }
              default -> 3;
            };
            if (?a > 2?) {
              return 1;
            } else {
              return d;
            }
          }
        }
    """,
    "A.cs": """
        class A
        {
            bool F(string s, out int n)
            {
                n = 0;
                if (!int.TryParse(s, out var m))
                {
                    [return false;]
                }
                [Use(m);]
                [switch (m)
                {
                    case 1:
                        [Use(m);]
                        break;
                    default:
                        return false;
                }]
                [if (?m > 1?)
                {
                    [Use(m);]
                }]
                return true;
            }
        }
    """,
    "a.go": """
        package a
        func f(a int) (int, error) {
        	b := a + 1
        	[b += 1]
        	[if c := g(b); ?c > 1? {
        		[g(c)]
        	} else [if ?c > 2? {
        		[g(b)]
        	}]]
        	[defer func() {
        		[g(1)]
        	}()]
        	[if ?b > 2? {
        		[return 1, nil]
        	}]
        	return b, nil
        }
        func g(a int) int {
        	[if ?a > 3? {
        		[return 1]
        	}]
        	panic("no")
        }
    """,
    "a.rs": """
        struct A;
        fn f(a: i32) -> i32 {
            let b;
            b = 3;
            let mut c = a;
            [c += b;]
            [if ?a > 1? {
                [c += 1;]
            }]
            [if let Some(d) = g(c) {
                [return d;]
            }]
            let e = match c {
                1 => {
                    [g(1);]
                    2
                }
                _ => {
                    [g(2);]
                    return 3;
                }
            };
            e
        }
        fn g(a: i32) -> Option<i32> {
            [for i in 0..a {
                [if ?i > 2? {
                    [h();]
                }]
            }]
            None
        }
        const fn k(a: i32) -> i32 {
            k(a);
            a
        }
        fn h() {
            [k(1);]
        }
    """,
}


def files_of(project, name: str, source: str):
    """The pieces of a file where all but its first line is new."""
    project.write(name, source.split("\n")[0] + "\n")
    project.commit()
    project.write(name, source)
    change = read_change(project.root, "HEAD")
    (judge,) = judges(
        change, project.root, python="python", args=[], jobs=1, examples=False, only=[],
        command="true", say=print,
    )  # fmt: skip
    return judge.files


def board_of(project, name: str, source: str) -> tuple[Board, Path]:
    board = Board()
    (parts,) = files_of(project, name, source)
    board.add(parts.file.path, parts)
    return board, parts.file.path


@pytest.mark.parametrize("name", SAMPLES)
def test_only_what_compiles_gets_a_switch(project, name):
    marked = dedent(SAMPLES[name]).lstrip("\n")
    source = re.sub(r"[\[\]?]", "", marked)
    board, _ = board_of(project, name, source)
    texts: dict[tuple[int, int], str] = {}
    for _, switch in board.switches.values():
        marks = "??" if switch.always else "[]"
        for place, mark in zip((switch.start, switch.end), marks, strict=True):
            texts[place] = texts.get(place, "") + mark
    assert insert(source, texts) == marked


SOURCE = """class A {
  int f(int a) {
    int b = a;
    b += 1;
    if (b > 2) {
      b = 2;
    }
    try {
      b = g(b);
    } catch (Exception e) {
      h(e);
    }
    return b;
  }
}
"""


def test_a_switch_is_off_when_all_its_lines_are_gone(project):
    board, path = board_of(project, "A.java", SOURCE)
    numbers = {min(s.lines): n for n, (_, s) in board.switches.items() if not s.always}
    (always,) = (n for n, (_, s) in board.switches.items() if s.always)

    assert board.choose({path: {4}}, {}) == {numbers[4]}
    assert board.choose({path: {5}}, {}) == {always}
    assert board.choose({path: {6}}, {}) == {numbers[6]}
    assert board.choose({path: {5, 6}}, {}) == {always, numbers[5], numbers[6]}
    # Without the declaration nothing compiles, so that what is off is not all there is to it.
    assert not board.choose({path: {3, 4}}, {})
    # The rest of a `catch` would stay, and catch what has to go on.
    assert not board.choose({path: {8, 10, 11, 12}}, {})
    assert board.choose({path: {11}}, {}) == {numbers[11]}
    # What is known not to be needed is off too, but is no reason to ask.
    assert board.choose({path: {4, 11}}, {path: {4}}) == {numbers[4], numbers[11]}
    assert not board.choose({path: {4}}, {path: {4}})


def test_what_does_not_compile_goes_without_switches(project):
    more = "}\n  void k() {\n    g(1);\n  }\n}"
    board, path = board_of(project, "A.java", SOURCE.replace("}\n}", more))
    last = max(board.switches, key=lambda n: board.switches[n][1].start)
    board.refuse(f"[ERROR] /tmp/copy/{path.name}:[9,11] variable b might be missing")
    assert board.switches.keys() - board.broken == {last}
    assert board.around(path, {(3, 4): "hit();"}, "on(%d)")[3, 4] == "hit();"
    board.refuse("who knows")
    assert board.is_empty


def test_where_a_compiler_finds_an_error():
    files = [Path("/r/src/a/mod.rs"), Path("/r/src/b/mod.rs"), Path("/r/x/Shop.cs")]
    log = (
        "warning: unused\n --> src/a/mod.rs:1:2\nerror[E0381]: used\n  --> src/b/mod.rs:12:5\n"
        "/tmp/copy/x/Shop.cs(73,48): error CS8629: no\n/tmp/copy/x/Shop.cs(7,4): warning CS1: no\n"
        "src/b/MyShop.cs(3,4): error CS1: no\n"
    )
    assert errors_in(log, files) == {(files[1], 12), (files[2], 73)}
