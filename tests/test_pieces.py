import difflib
from pathlib import Path
from textwrap import dedent

from zavorra.changes import ChangedFile, Hunk
from zavorra.meaning import meaning_of
from zavorra.pieces import FilePieces


def new_file(source):
    lines = dedent(source).lstrip("\n").split("\n")
    file = ChangedFile(Path("app.py"), "app.py", lines, "utf-8", [Hunk(1, len(lines), ())])
    return FilePieces(file)


def pieces(parts):
    return {
        (p.kind, p.file.lines[p.start - 1].strip()): p
        for top in parts.statements
        for p in top.walk()
    }


def without(source, *keys):
    parts = new_file(source)
    found = pieces(parts)
    return parts.render([found[key] for key in keys])


def test_every_piece_alone_leaves_valid_python_or_nothing():
    parts = new_file('''
        import os


        @decorated(
            1,
        )
        def f(x):
            """Doc."""
            with open(x) as g, \\
                    open(x) as h:
                pass
            for a in x:
                print(a)
            else:
                print("none")
            match x:
                case 1:
                    return 1
                case _:
                    return 2
            while x: x -= 1
            a = 1; b = 2
            try:
                f()
            except* ValueError:
                pass
            finally:
                g()


        class A:
            y = 1

            async def m(self):
                async with self:
                    return await self
    ''')
    found = list(pieces(parts).values())
    assert len(found) > 12
    assert not any(p.file.lines[p.start - 1].strip() == "a = 1; b = 2" for p in found)
    for piece in found:
        assert parts.render([piece]) != parts.file.source


def test_the_only_statement_of_a_body_becomes_pass():
    source = """
        def f(x):
            print(x)
    """
    assert without(source, ("delete", "print(x)")) == "def f(x):\n    pass\n"


def test_a_docstring_is_body_enough():
    source = '''
        def f(x):
            """Doc."""
            print(x)
    '''
    assert without(source, ("delete", "print(x)")) == 'def f(x):\n    """Doc."""\n'


def test_a_try_is_taken_from_around_its_body():
    source = '''
        def f(x):
            try:
                y = """a
                b"""
                return g(x, y)
            except (TypeError, ValueError):
                return None
    '''
    assert without(source, ("try", "try:")) == (
        'def f(x):\n    y = """a\n        b"""\n    return g(x, y)\n'
    )


def test_nested_wrappers_go_together():
    source = """
        def f(x):
            if x:
                try:
                    g(x)
                    h(x)
                except ValueError:
                    pass
    """
    assert without(source, ("if", "if x:"), ("try", "try:"), ("delete", "h(x)")) == (
        "def f(x):\n    g(x)\n"
    )


def test_elif_and_else_are_pieces():
    source = """
        def f(x):
            if x == 1:
                return 1
            elif x == 2:
                return 2
            else:
                return 3
    """
    assert without(source, ("delete", "else:")) == (
        "def f(x):\n    if x == 1:\n        return 1\n    elif x == 2:\n        return 2\n"
    )
    assert without(source, ("delete", "elif x == 2:")) == (
        "def f(x):\n    if x == 1:\n        return 1\n"
    )


def test_comments_and_docstrings_are_not_judged():
    parts = new_file('''
        """Module."""

        # A comment.
        def f():
            """Doc,
            on two lines."""
            return 1  # why
    ''')
    assert sorted(parts.judged) == [4, 7]


def test_what_no_test_could_notice_is_not_a_piece():
    parts = new_file("""
        from __future__ import annotations
        from typing import TYPE_CHECKING, overload
        if TYPE_CHECKING:
            from os import PathLike
        __all__ = ["f"]
        logger = logging.getLogger(__name__)
        @overload
        def f(x: int) -> int: ...
        class A:
            __slots__ = ("x",)
        def g():
            logger.info("called")
            assert x
            return 1
        if __name__ == "__main__":
            g()
    """)
    assert {line for _, line in pieces(parts)} == {
        "from typing import TYPE_CHECKING, overload",
        "class A:",
        "def g():",
        "return 1",
    }


def test_comments_and_blank_lines_go_with_the_code():
    source = """
        a = 1


        # About f.
        def f():
            return 1


        b = 2
    """
    assert without(source, ("delete", "def f():")) == "a = 1\n\n\nb = 2\n"


def changed_file(before, after):
    old, new = (dedent(text).lstrip("\n") for text in (before, after))
    matcher = difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), False)
    hunks = [
        Hunk(c + 1, d, tuple(old.split("\n")[a:b]))
        for tag, a, b, c, d in matcher.get_opcodes()
        if tag in {"insert", "replace"}
    ]
    file = ChangedFile(Path("app.py"), "app.py", new.split("\n"), "utf-8", hunks)
    file.old_source = old
    return FilePieces(file)


def test_edited_and_reindented_lines_are_not_added_ones():
    parts = changed_file(
        """
        def f(x):
            value = compute(x)
            return value
        """,
        """
        def f(x):
            if x:
                value = compute(x, 1)
            else:
                raise ValueError(x)
            return value
        """,
    )
    assert sorted(parts.judged) == [2, 4, 5]
    assert parts.render([p for p in parts.statements if p.kind == "if"]) == (
        "def f(x):\n    value = compute(x, 1)\n    return value\n"
    )


def test_an_old_line_is_not_taken_for_a_new_one_like_it():
    parts = changed_file(
        "def f(out, n):\n    out[:0] = [1] * n\n",
        """
        def f(out, n):
            if n:
                out[n:n] = [1] * n
            else:
                out[:0] = [1] * n
        """,
    )
    assert 5 not in parts.judged


def test_only_what_could_be_taken_out_counts():
    parts = changed_file(
        "from a import b, c\nf(\n    1,\n)\n",
        "from a import (\n    b,\n    c,\n)\nf(\n    1,\n    option=True,\n)\ng()\n",
    )
    assert sorted(parts.judged) == [9]


def test_a_renamed_function_is_not_a_new_one():
    body = "    a = first(x)\n    b = second(a)\n    return third(b)\n"
    parts = changed_file("def f(x):\n" + body, "def renamed(x):\n" + body)
    assert not parts.statements


def test_a_new_function_is_one_piece_even_when_git_matches_its_lines():
    old = "def f(x):\n    a = first(x)\n    return a\n"
    new = "def g(y):\n    b = second(y)\n    c = third(b)\n    d = b + c\n    return a\n\n\n" + old
    parts = changed_file(old, new)
    assert [(p.start, p.end) for p in parts.statements] == [(1, 5)]


def test_types_and_layout_change_no_meaning():
    before = """
        def f(x, y=1):
            z = g(x)
            return z
    """
    after = '''
        T = TypeVar("T")


        @overload
        def f(x: int) -> int: ...


        def f(
            x: int | str,
            y: int = 1,
        ) -> int:
            """Doc."""
            z: int = cast("int", g(x))
            logger.debug("z: %s", z)
            return z
    '''
    assert meaning_of(dedent(before)) == meaning_of(dedent(after))
    assert meaning_of(dedent(before)) != meaning_of(dedent(after).replace("= 1", "= 2"))
