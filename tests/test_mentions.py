"""Which names a file says, when only a name tells that something is still needed."""

from __future__ import annotations

from zavorra.mentions import _names

SOURCE = """
import os

LIMIT = 1


def outer(size, most=LIMIT):
    box = size + helper(most)

    def inner():
        return box + top

    return [each for each in inner() if each in others]


class Shelf(Base):
    wood = oak

    def add(self) -> Result:
        self.count = 1
        return self.store("module.part:thing")
"""


def test_a_variable_of_a_function_is_not_a_global_one():
    names = _names(SOURCE, "shop.py")
    used = {name for name in names.used if not name.startswith(".")}
    assert {"LIMIT", "helper", "top", "others", "Base", "oak", "Result", "store", "thing"} <= used
    assert not used & {"size", "most", "box", "inner", "each", "self", "wood", "outer", "Shelf"}
    assert {"LIMIT", "outer", "Shelf", ".wood", ".add"} <= names.defined


def test_what_cannot_be_read_uses_every_word():
    assert {"helper", ".helper"} <= _names("def f(:\n    helper()", "shop.py").used
