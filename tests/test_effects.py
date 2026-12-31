"""What each finding does, as far as the tests can show."""

import json
import os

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


NO_FORKS = not hasattr(os, "fork")


@pytest.mark.skipif(NO_FORKS, reason="needs forks")
@pytest.mark.parametrize(
    ("code", "test", "call", "with_it", "without"),
    [
        (
            "LIMIT = 100\n\n\ndef f(x):\n    if x > LIMIT:\n        x = LIMIT\n    return x\n",
            "f(5) == 5",
            "x = 101",
            "returns 100",
            "returns 101",
        ),
        (
            "def f(x, mode='fast'):\n    if mode == 'exact':\n        return x * 2\n    return x\n",
            "f(5) == 5",
            "mode = 'exact'",
            "returns 10",
            "returns 5",
        ),
        (
            "def f(x):\n    try:\n        return x['a']\n    except KeyError:\n        return 0\n",
            "f({'a': 5}) == 5",
            "x = {}",
            "returns 0",
            "raises KeyError",
        ),
        (
            "class Box:\n    def __init__(self):\n        self.closed = False\n\n"
            "    def get(self):\n        if self.closed:\n            return 1\n        return 2\n"
            "\n\ndef f(x):\n    return Box().get()\n",
            "f(5) == 2",
            "self.closed = True",
            "returns 1",
            "returns 2",
        ),
        (
            "async def g(x):\n    if x is None:\n        return 0\n    return x + 1\n\n\n"
            "def f(x):\n    return asyncio.run(g(x))\n",
            "f(5) == 6",
            "x = None",
            "returns 0",
            "raises TypeError",
        ),
        (
            "def f(x):\n    while x > 10:\n        if x == 12:\n            x = 3\n"
            "        x -= x < 12 or x > 12\n    return x\n",
            "f(11) == 10",
            "x = 12",
            "returns 2",
            "never ends",
        ),
        (
            "def twice(g):\n    def inner(x):\n        if not x:\n            return None\n"
            "        return g(x) * 2\n\n    return inner\n\n\n@twice\ndef f(x):\n    return x\n",
            "f(5) == 10",
            "x = 0",
            "returns None",
            "returns 0",
        ),
    ],
)
def test_a_call_in_which_it_matters(project, capsys, code, test, call, with_it, without):
    project.write("app.py", "import asyncio\n")
    project.commit()
    project.write("app.py", f"import asyncio\n\n\n{code}")
    project.write("test_app.py", f"from app import f\n\ndef test_f():\n    assert {test}\n")
    main(["--json"])
    examples = [f["example"] for f in json.loads(capsys.readouterr().out)["findings"]]
    example = {"call": call, "with": with_it, "without": without, "only_error": False}
    assert example in examples


@pytest.mark.skipif(NO_FORKS, reason="needs forks")
def test_other_calls_cannot_do_harm(project, capsys):
    """They cannot write files or start programs, and nothing of them stays."""
    project.write("app.py", "import os\n")
    project.commit()
    project.write(
        "app.py",
        "import os\nimport subprocess\n\nCALLS = []\n\n\ndef f(name, log):\n"
        "    name = str(name)\n    CALLS.append(name)\n    log.write(name)\n    log.flush()\n"
        "    if name != 'a':\n        open(name + 'x.txt', 'w').close()\n"
        "        subprocess.run(['touch', name + 'y.txt'])\n        os.mkdir(name + 'z.txt')\n"
        "    return len(CALLS)\n",
    )
    project.write(
        "test_app.py",
        "from app import f\n\ndef test_f():\n    with open('log', 'a+') as log:\n"
        "        assert f('a', log) == 1\n",
    )
    main(["--json"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert "name = str(name)" in [finding["code"] for finding in findings]
    assert not list(project.root.glob("*x.txt")) + list(project.root.glob("*[yz].txt"))
    assert set(project.read("log")) == {"a"}


@pytest.mark.skipif(NO_FORKS, reason="needs forks")
def test_a_check_that_only_changes_the_error(project, capsys):
    project.write("app.py", "import os\n")
    project.commit()
    project.write(
        "app.py",
        "import os\n\n\ndef f(x):\n    if x is None:\n        raise ValueError('no x')\n"
        "    return x + 1\n",
    )
    project.write("test_app.py", "from app import f\n\ndef test_f():\n    assert f(1) == 2\n")
    main([])
    assert (
        "changes only the error with x = None: raises ValueError, without it raises TypeError"
    ) in capsys.readouterr().out
    main(["--no-examples"])
    assert "x = None" not in capsys.readouterr().out


def test_what_depends_on_the_time_is_not_an_effect(project, capsys):
    """With a clock so slow that most runs see the same time."""
    project.write("app.py", "import time\n")
    project.commit()
    project.write(
        "app.py",
        "import time\n\n\ndef f(x):\n    x = [x, int(time.time() * 2)]\n    x.reverse()\n"
        "    x.reverse()\n    x = list(x)\n    return x\n",
    )
    project.write("test_app.py", "from app import f\n\ndef test_f():\n    assert len(f(1)) == 2\n")
    for jobs in ("1", "4"):
        main(["--json", "--fresh", "-j", jobs])
        findings = json.loads(capsys.readouterr().out)["findings"]
        assert "unchecked" not in {f["effect"] for f in findings if f["start"] == 8}
