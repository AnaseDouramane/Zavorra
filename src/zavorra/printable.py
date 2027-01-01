"""Show text that someone else wrote: it can have letters that do something in a terminal."""

from __future__ import annotations

import re

# Controls, and what turns the direction of the text around so that it reads as something else.
_ACTS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def printable(text: str) -> str:
    """The same, with the letters that are not to be seen written out. Lines stay lines."""
    return _ACTS.sub(lambda match: ascii(match[0])[1:-1], text)


def in_line(text: str) -> str:
    """The same for a name, which can have the end of a line in it."""
    return printable(text).replace("\n", "\\n").replace("\t", "\\t")
