"""What compilers say, and what follows from it for other tries."""

from __future__ import annotations

from textwrap import dedent

import pytest

from zavorra.languages.lessons import Lessons

CODE = ["int parent = 1;", "use(parent);", "log(parent);", "other();"]
SAID = {
    "a.java": [
        """
        [INFO] -------------------------------------------------------------
        [ERROR] COMPILATION ERROR :
        [ERROR] {place}/a.java:[2,5] cannot find symbol
        [ERROR]   symbol:   variable parent
        [ERROR]   location: class org.jsoup.nodes.Node
        """,
        """
        {place}/a.java:2: error: cannot find symbol
        use(parent);
            ^
          symbol:   variable parent
          location: class Node
        """,
    ],
    "a.cs": [
        "{place}/a.cs(2,5): error CS0103: The name 'parent' does not exist in the current "
        "context [{place}/a.csproj]",
        "{place}/a.cs(2,5): error CS1061: 'Node' does not contain a definition for 'parent' and "
        "no accessible extension method 'parent' accepting a first argument [{place}/a.csproj]",
    ],
    "a.go": [
        "# example.com/shop\n./a.go:2:5: undefined: parent",
        "vet: ./a.go:2:5: undefined: shop.parent",
        "./a.go:2:5: n.parent undefined (type Node has no field or method parent)",
    ],
    "a.rs": [
        """
        error[E0425]: cannot find value `parent` in this scope
         --> a.rs:2:5
          |
        2 | use(parent);
          |     ^^^^^^ not found in this scope
        """,
        "error[E0599]: no method named `parent` found for struct `Node` in the current scope\n"
        "   --> a.rs:2:5",
    ],
    "a.c": [
        "a.c:2:5: error: 'parent' undeclared (first use in this function)",
        "a.c:2:5: error: use of undeclared identifier 'parent'",
    ],
}


@pytest.fixture
def read(tmp_path):
    """Lessons from what was said of a file without some lines, and how to ask them."""

    def read(name, said, *gone):
        root, place = tmp_path / "project", tmp_path / "copy"
        for folder in (root, place):
            folder.mkdir(exist_ok=True)
            (folder / name).write_text("\n".join(CODE))
        path = root / name
        lessons = Lessons(root, {path: "\n".join(CODE)})
        lessons.learn({path: without(*gone)}, said.replace("{place}", str(place)), place, place)
        return lambda *gone: lessons.fails({path: without(*gone)})

    def without(*gone):
        return "\n".join("" if n in gone else line for n, line in enumerate(CODE, 1))

    return read


@pytest.mark.parametrize(
    ("name", "said"), [(name, dedent(said)) for name, each in SAID.items() for said in each]
)
def test_a_name_that_was_missed_is_missed_again(read, name, said):
    fails = read(name, said, 1)
    assert fails(1)
    assert fails(1, 4)
    assert fails(1, 3)
    assert not fails(1, 2, 3)  # the line that needs it is gone, too
    assert not fails(4)


def test_what_nothing_uses_any_more(read):
    fails = read("a.go", "./a.go:1:5: declared and not used: parent", 2, 3)
    assert fails(2, 3)
    assert not fails(2)
    assert not fails(1, 2, 3)


def test_an_error_about_something_else_teaches_nothing(read):
    assert not read("a.go", "./a.go:2:5: undefined: parent", 4)(4)
    assert not read("a.go", "./b.go:2:5: undefined: parent", 1)(1)
    assert not read("a.go", "./a.go:4:5: undefined: parent", 1)(1)


def test_lines_that_moved_tell_nothing(tmp_path):
    path = tmp_path / "a.go"
    path.write_text("\n".join(CODE))
    lessons = Lessons(tmp_path, {path: "\n".join(CODE)})
    lessons.learn({path: "\n".join(CODE[1:])}, "./a.go:2:5: undefined: parent", tmp_path, tmp_path)
    assert not lessons.fails({path: "\n".join(CODE[1:])})
