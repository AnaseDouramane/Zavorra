"""What each finding does, as far as the tests can show."""

import json

import pytest

from zavorra.cli import main

FAST = """

class Box:
    def __init__(self):
        self.items = [1]

    def clear(self):
        while self.items:
            self.items.pop()


class FastBox(Box):
    def clear(self):
        self.items.clear()
"""


@pytest.mark.parametrize(
    ("body", "test", "effect", "detail"),
    [
        # The tests only give it lists.
        ("    x = list(x)\n    return sum(x)\n", "f([1, 2]) == 3", "nothing", ""),
        (
            "    if x in SEEN:\n        return SEEN[x]\n    SEEN[x] = sum(range(x))\n"
            "    return SEEN[x]\n",
            "f(5) == f(5) == 10",
            "work",
            "",
        ),
        (
            "    if x < 0:\n        x = 0\n    return x\n",
            "f(-1) != 9",
            "unchecked",
            "returns -1, not 0",
        ),
        ("    x.append(1)\n    return 3\n", "f([]) == 3", "unchecked", "leaves another x"),
        (
            "    print(x)\n    return 3\n",
            "f(1) == 3",
            "unchecked",
            "what it prints or logs changes",
        ),
        ("    yield x\n    yield 2\n", "2 in f(1)", "unchecked", "yields 2, not 1"),
        ("    if x == 5:\n        return 6\n    return x\n", "f(1) == 1", "never runs", ""),
        # The same every time only by chance.
        (
            "    import time\n    x = [x, time.time_ns()]\n    x.reverse()\n    return x\n",
            "len(f(1)) == 2",
            "unknown",
            "",
        ),
        (
            "    with open(x, 'w') as file:\n        file.write('a')\n        file.write('b')\n",
            "f(__file__ + '.txt') is None",
            "unchecked",
            "writes something else to test_app.py.txt",
        ),
    ],
)
def test_effects(project, capsys, body, test, effect, detail):
    project.write("app.py", "import os\n")
    project.commit()
    project.write("app.py", f"import os\n\nSEEN = {{}}\n\n\ndef f(x):\n{body}")
    project.write("test_app.py", f"from app import f\n\ndef test_f():\n    assert {test}\n")
    main(["--json"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    seen = {(finding["effect"], finding["detail"].split("/")[0]) for finding in findings}
    assert (effect, detail) in seen, findings


def test_a_method_that_another_class_has_too(project, capsys):
    project.write("app.py", "import os\n")
    project.commit()
    project.write("app.py", "import os\n" + FAST)
    project.write(
        "test_app.py",
        "import app\n\ndef test():\n    for kind in (app.Box, app.FastBox):\n"
        "        box = kind()\n        box.clear()\n        assert box.items == []\n",
    )
    main([])
    out = capsys.readouterr().out
    assert "same results without it, with more work" in out
    assert "2 run in tests, only to save work" in out


def test_names_that_nothing_uses(project, capsys):
    project.write("app.py", "import os\n")
    project.write("script.py", "import app\n\napp.used()\n")
    project.commit()
    project.write(
        "app.py",
        "import os\n\nLIMIT = 3\n\n\ndef f(x):\n    return x\n\n\ndef used():\n    return 1\n"
        "\n\ndef above(x):\n    return x > LIMIT\n",
    )
    project.write("test_app.py", "import app\n\ndef test_f():\n    assert app.f(1) == 1\n")
    main(["--json"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert [(finding["code"], finding["reason"]) for finding in findings] == [
        ("LIMIT = 3", "only lines that can go use it"),
        ("def used():", "no test runs it"),
        ("def above(x):", "nothing in the project uses it"),
    ]
