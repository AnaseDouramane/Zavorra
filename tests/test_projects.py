"""Projects set up in ways that once gave a wrong answer, or none."""

import json
import multiprocessing
import os
import signal
import subprocess
import sys
import time

import pytest

from zavorra.cli import main

F = "def f(x):\n    return x\n"
UNUSED = f"{F}\n\ndef unused():\n    return 2\n"
TEST = "from app import f\n\ndef test_f():\n    assert f(1) == 1\n"
IDLE = "def f(x):\n    if x == 99:\n        return 5\n    y = 1\n    return x\n"


@pytest.fixture
def app(project):
    project.write("app.py", F)
    project.write("test_app.py", TEST)
    project.commit()
    project.write("app.py", UNUSED)
    return project


def found(capsys, *args):
    capsys.readouterr()
    assert main(["--json", *args]) == 0
    findings = json.loads(capsys.readouterr().out)["findings"]
    return [(f["file"], f["start"], f["end"]) for f in findings]


def test_empty_files(app, capsys):
    app.write("package/__init__.py", "")
    app.write("package/later.py", "# nothing yet\n")
    assert found(capsys) == [("app.py", 5, 6)]


def test_files_that_no_test_imports(app, capsys):
    app.write("setup.py", "from setuptools import setup\nsetup()\n")
    app.write("template/{{name}}.py", "import {{name}}\n")
    app.write("env/pyvenv.cfg", "")
    app.write("env/library.py", "a = 1\n")
    assert main([]) == 0
    out, err = capsys.readouterr()
    assert "2 of 2 added lines" in out
    assert "no test imports them: setup.py\n" in err
    main(["--json"])
    assert json.loads(capsys.readouterr().out)["not_judged"] == ["setup.py"]
    assert "not valid Python: template/{{name}}.py, line 1" in err


def test_json_with_nothing_to_judge(project, capsys):
    project.write("app.py", F)
    project.write("test_app.py", TEST)
    project.commit()
    project.write("app.py", F + "# only a comment\n")
    assert found(capsys) == []
    project.write("tasks.py", "import os\nprint(os.name)\n")
    assert found(capsys) == []
    main(["--json"])
    result = json.loads(capsys.readouterr().out)
    assert (result["judged_lines"], result["not_judged"]) == (0, ["tasks.py"])


def test_plugins_and_options_the_project_turns_off(app, capsys):
    app.write("pytest.ini", "[pytest]\npythonpath = .\naddopts = -p no:xdist -p no:cov\n")
    assert found(capsys) == [("app.py", 5, 6)]


def test_options_that_would_get_in_the_way(app, capsys):
    app.write("test_app.py", "def test_first():\n    assert 0\n\n" + TEST)
    assert found(capsys, "--", "-n2", "-x") == [("app.py", 5, 6)]


def test_test_files_with_another_name(app, capsys):
    app.write("pytest.ini", "[pytest]\npythonpath = .\npython_files = check_*.py\n")
    app.write("check_app.py", TEST + "\ndef helper():\n    return 1\n")
    assert found(capsys) == [("app.py", 5, 6)]


def test_code_only_a_doctest_needs(app, capsys):
    app.write("pytest.ini", "[pytest]\npythonpath = .\naddopts = --doctest-modules\n")
    app.write("app.py", f'{F}\n\ndef g():\n    """\n    >>> g()\n    2\n    """\n    return 2\n')
    assert found(capsys) == []


@pytest.mark.parametrize(
    "setting",
    [
        ("conftest.py", "pytest_plugins = ['plugin']\n"),
        ("pytest.ini", "[pytest]\npythonpath = .\naddopts = -p plugin\n"),
    ],
    ids=["conftest", "addopts"],
)
def test_a_change_to_a_pytest_plugin(project, capsys, setting):
    fixture = "import pytest\n\n\n@pytest.fixture\ndef one():\n    return 1\n"
    project.write("plugin.py", fixture)
    project.write(*setting)
    project.write("test_app.py", "def test_one(one):\n    assert one == 1\n")
    project.commit()
    project.write("plugin.py", f"{fixture}\n\ndef unused():\n    return 2\n")
    assert found(capsys) == [("plugin.py", 9, 10)]


@pytest.mark.parametrize(
    ("tests", "dropped"),
    [
        (
            f"{TEST}\n\nimport os, pytest\n\n"
            "@pytest.mark.parametrize('x', [1], ids=[os.urandom(8).hex()])\n"
            "def test_other_name(x):\n    assert f(x)\n",
            True,
        ),
        (
            "from app import f\n\nran = []\n\ndef test_first():\n    ran.append(1)\n\n"
            "def test_second():\n    assert ran and f(1) == 1\n",
            False,
        ),
    ],
    ids=["another name each time", "needs another test"],
)
def test_tests_that_fail_without_a_reason(app, capsys, tests, dropped):
    app.write("app.py", IDLE)
    app.write("test_app.py", tests)
    assert main([]) == 0
    out, err = capsys.readouterr()
    assert "3 of 3 added lines" in out
    assert ("do not pass every time" in err) == dropped


@pytest.mark.parametrize("times", [5, 10, 14])
def test_a_test_that_fails_from_some_moment_on(app, tmp_path_factory, capsys, times):
    """It fails whatever is gone: what the other tests say still holds."""
    log = tmp_path_factory.mktemp("log") / "log"
    app.write("app.py", f"{IDLE}\n\ndef never(x):\n    print(x)\n    return 2\n")
    app.write(
        "test_app.py",
        f"{TEST}\n\nimport os\n\ndef test_moody():\n    assert f(1) == 1\n"
        f"    with open({str(log)!r}, 'a') as log:\n        log.write('x')\n"
        f"    assert os.path.getsize({str(log)!r}) < {times}\n",
    )
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "def never(x):" in out
    assert "y = 1" in out


def test_no_test_that_passes_every_time(app, capsys):
    app.write(
        "test_app.py",
        "import os\nfrom app import f\n\ndef test_f():\n    f(1)\n"
        "    assert not os.path.exists('ran')\n    open('ran', 'w').close()\n",
    )
    app.write("app.py", IDLE)
    assert main([]) in (0, 2)
    out, err = capsys.readouterr()
    assert "can go" not in out
    assert "no test passes every time" in err


@pytest.mark.skipif(sys.platform != "linux", reason="only there do stacks count")
def test_many_threads_are_not_too_much_memory(app, capsys):
    app.write("app.py", "def f(x):\n    y = 1\n    return x\n")
    app.write(
        "test_app.py",
        "import threading\nfrom app import f\n\ndef test_f():\n    done = threading.Event()\n"
        "    threads = [threading.Thread(target=done.wait) for _ in range(300)]\n"
        "    for thread in threads:\n        thread.start()\n    done.set()\n"
        "    assert f(1) == 1\n",
    )
    assert found(capsys) == [("app.py", 2, 2)]


def test_apply_puts_back_what_a_program_reads_from_the_disk(app, capsys):
    app.write(
        "test_app.py",
        "import subprocess, sys\nimport app\n\ndef test_unused():\n"
        "    code = 'import sys; sys.path.insert(0, \".\"); import app; app.unused()'\n"
        "    subprocess.run([sys.executable, '-I', '-c', code], check=True)\n",
    )
    assert main(["--apply"]) == 2
    assert "test_app.py::test_unused would fail" in capsys.readouterr().err
    assert app.read("app.py") == UNUSED


def test_apply_does_not_blame_the_change_for_tests_that_fail_anyway(app, monkeypatch, capsys):
    states = []

    def fails(judge, tests):
        states.append(app.read("app.py") == UNUSED)
        return tests

    monkeypatch.setattr("zavorra.judge.PythonJudge.fails_on_disk", fails)
    assert main(["--apply"]) == 0
    assert states == [False, False, False, True]
    assert app.read("app.py") != UNUSED


def test_a_shallow_clone_says_what_to_do(app, tmp_path_factory, monkeypatch, capsys):
    app.commit()
    clone = tmp_path_factory.mktemp("clone")
    app.git("clone", "-q", "--depth=1", app.root.as_uri(), str(clone))
    monkeypatch.chdir(clone)
    assert main([]) == 2
    assert "fetch-depth: 0" in capsys.readouterr().err


def test_git_set_to_join_hunks(app, capsys):
    app.git("config", "diff.interHunkContext", "9")
    app.write("app.py", f"a = 1\n{F}b = 1\n")
    assert found(capsys) == [("app.py", 1, 1), ("app.py", 4, 4)]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "latin-1"])
def test_a_patch_in_the_encoding_of_the_file(app, encoding):
    start = "# coding: latin-1\n" if encoding == "latin-1" else ""
    path = app.root / "app.py"
    path.write_bytes(f"{start}w = 'è'\n{F}".encode(encoding))
    app.commit()
    path.write_bytes(f"{start}unused = 1\nw = 'è'\n{F}".encode(encoding))
    command = [sys.executable, "-m", "zavorra", "--diff"]
    patch = subprocess.run(command, cwd=app.root, check=True, stdout=subprocess.PIPE).stdout
    subprocess.run(["git", "apply", "-"], input=patch, cwd=app.root, check=True)
    assert path.read_bytes() == f"{start}w = 'è'\n{F}".encode(encoding)


def test_windows_line_ends_stay(app):
    source = f"{F}\n\nclass A:\n    a = 1\n".replace("\n", "\r\n")
    (app.root / "app.py").write_bytes(source.encode())
    app.write("test_app.py", f"{TEST}\ndef test_a():\n    from app import A\n    A()\n")
    assert main(["--apply"]) == 0
    text = (app.root / "app.py").read_bytes()
    assert b"pass\r\n" in text and text.count(b"\n") == text.count(b"\r\n")


@pytest.mark.skipif(sys.platform == "win32", reason="no such signals")
@pytest.mark.parametrize(("signum", "code"), [(signal.SIGINT, 0), (signal.SIGTERM, 130)])
def test_stopping_is_quick_and_leaves_nothing(app, tmp_path_factory, signum, code):
    app.write("app.py", IDLE)
    app.write(
        "test_app.py",
        "import os, time\nfrom app import f\n\ndef test_f():\n"
        "    time.sleep(60 if os.path.exists('slow') else 0)\n    open('slow', 'w').close()\n"
        "    assert f(1) == 1\n",
    )
    temporary = tmp_path_factory.mktemp("temporary")
    process = subprocess.Popen(
        [sys.executable, "-m", "zavorra"],
        cwd=app.root,
        env={**os.environ, "TMPDIR": str(temporary)},
        stderr=subprocess.PIPE,
    )
    assert process.stderr
    for line in process.stderr:
        if b"test passes" in line:
            break
    time.sleep(1)
    process.send_signal(signum)
    assert process.wait(10) == code
    assert not list(temporary.iterdir())


def test_no_name_is_left_undefined(app, capsys):
    # The code that uses them is old, or an annotation: no test would notice.
    old = "\n\ndef old(x):\n    if x == 99:\n        return x\n    return x\n"
    app.write("app.py", F + old)
    app.commit()
    app.write(
        "app.py",
        "from __future__ import annotations\n\nimport json\nfrom fractions import Fraction\n\n\n"
        "def new(x):\n    text = json.dumps(x)\n    size = len(text)\n    return size\n\n\n"
        + F.replace("(x)", "(x: Fraction)")
        + old.replace("        return x\n", "        return new(x)\n"),
    )
    assert found(capsys) == []


@pytest.mark.parametrize(
    ("code", "check"),
    [
        ("import sys\n\nif sys.version_info >= (3, 99):\n    a = 1\nelse:\n    a = 2\n", "app.a"),
        ("try:\n    import json\nexcept ImportError:\n    json = None\n", "app.json"),
        ("class A:\n    __slots__: list[str] = []\n", "app.A()"),
        (
            "def g(x):\n    for y in x:\n        return y\n    return None\n",
            "app.g([3]) == 3 and app.g([]) is None",
        ),
    ],
    ids=["python version", "optional package", "slots", "last return"],
)
def test_code_that_one_run_cannot_judge(app, capsys, code, check):
    app.write("app.py", f"unused = 1\n{code}\n\n{F}")
    app.write("test_app.py", f"import app\n\ndef test():\n    assert app.f(1) == 1 and {check}\n")
    assert found(capsys) == [("app.py", 1, 1)]


def test_a_removal_that_only_luck_allows(app, capsys):
    """Without the sort, the order of the set is right with one hash seed and not with another."""

    def order(names, seed):
        code = f"print(*{{{', '.join(map(repr, names))}}})"
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        return done.stdout.split()

    names = next(
        names
        for n in range(100)
        if order(names := [f"a{n}", f"b{n}"], "0") == names != order(names, "1")
    )
    app.write(
        "app.py",
        f"{F}\n\ndef names():\n    found = list({set(names)!r})\n    found.sort()\n"
        "    return found\n",
    )
    app.write("test_app.py", f"import app\n\ndef test():\n    assert app.names() == {names}\n")
    assert found(capsys) == []


def test_tests_that_look_at_the_disk_are_named(app, capsys):
    app.write(
        "test_app.py",
        "import subprocess, sys\nfrom pathlib import Path\nimport app\n\n"
        "def test_f():\n    assert app.f(1) == 1\n\n"
        "def test_reads():\n    assert 'def f' in Path(app.__file__).read_text()\n\n"
        "def test_starts():\n    subprocess.run([sys.executable, '-I', '-c', ''], check=True)\n\n"
        "def test_starts_and_is_seen():\n    subprocess.run([sys.executable, '-c', ''])\n",
    )
    assert main(["--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["tests_not_seen"] == [
        "test_app.py::test_reads",
        "test_app.py::test_starts",
    ]
    assert "test_app.py::test_reads" in err


def test_a_script_that_was_left_behind(app, capsys):
    app.write("app.py", UNUSED)
    app.write("repro_bug.py", "import app\n\nprint(app.f(3))\n")
    app.write("tool.py", "print(1)\n")
    app.write("README.md", "Run `python tool.py`.\n")
    assert found(capsys) == [("app.py", 5, 6)]
    app.write("app.py", UNUSED + "\n")
    main([])
    err = capsys.readouterr().err
    assert "no test imports them: repro_bug.py, tool.py\n" in err
    assert "nothing in the project has their name: repro_bug.py\n" in err


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs forks")
def test_a_removal_that_passes_now_and_then(app, capsys):
    app.write(
        "app.py",
        f"import random\n\n\n{F}\n\ndef pick(x):\n    y = x\n    found = [2, 1]\n"
        "    random.shuffle(found)\n    found.sort()\n    return found\n",
    )
    app.write(
        "test_app.py",
        "import app\n\ndef test_f():\n    assert app.f(1) == 1\n\n"
        "def test_pick():\n    assert app.pick(0) == [1, 2]\n",
    )
    lines = found(capsys)
    assert ("app.py", 9, 9) in lines
    assert ("app.py", 12, 12) not in lines


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs forks")
def test_a_test_that_fails_now_and_then_is_named(app, capsys):
    app.write("app.py", f"{F}\n\ndef g(x):\n    y = x\n    return x\n")
    app.write(
        "test_app.py",
        "import random\nimport app\n\ndef test_f():\n    assert app.f(1) == 1\n\n"
        "def test_g():\n    assert app.g(1) == 1\n\n"
        "def test_sometimes():\n    app.g(1)\n    assert random.random() < 0.8\n\n"
        "def test_after():\n    assert app.g(2) == 2\n",
    )
    main(["--json"])
    result = json.loads(capsys.readouterr().out)
    # Only that one: not those that would have run after it.
    assert set(result["tests_left_out"]) <= {"test_app.py::test_sometimes"}
    lines = [(finding["start"], finding["end"]) for finding in result["findings"]]
    assert (6, 6) in lines or "test_app.py::test_sometimes" in result["tests_left_out"]


def test_a_line_that_cleans_up_for_the_next_test(app, capsys):
    app.write(
        "app.py",
        f"{F}\n\nstate = {{}}\n\n\ndef enter(x):\n    state['x'] = x\n\n\ndef leave():\n"
        "    state.pop('x')\n\n\ndef get(default):\n    if 'x' not in state:\n"
        "        return default\n    return state['x']\n",
    )
    app.write(
        "test_app.py",
        "import app\n\ndef test_f():\n    assert app.f(1) == 1\n\n"
        "def test_get():\n    assert app.get(0) == 0\n    app.enter(5)\n"
        "    assert app.get(0) == 5\n    app.leave()\n\n"
        "def test_again():\n    app.enter(0)\n    assert app.get(0) == 0\n    app.leave()\n",
    )
    lines = found(capsys)
    assert ("app.py", 16, 17) not in lines


POOL = """
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    import app

    def test_f():
        assert app.f(1) == 1

    def test_pool():
        with ProcessPoolExecutor(1, multiprocessing.get_context("{0}")) as pool:
            assert pool.submit(app.g, 1).result() == 2

    def test_terminated():
        pool = multiprocessing.get_context("{0}").Pool(1)
        assert pool.map(app.h, [1]) == [3]
        pool.terminate()
"""


@pytest.mark.parametrize("method", multiprocessing.get_all_start_methods())
def test_code_that_runs_in_other_processes(app, capsys, method):
    app.write(
        "app.py",
        f"{F}\n\ndef g(x):\n    y = x\n    return x + 1\n"
        "\n\ndef h(x):\n    y = x\n    return x + 2\n",
    )
    app.write("test_app.py", POOL.format(method))
    main(["--json"])
    result = json.loads(capsys.readouterr().out)
    assert [(f["start"], f["effect"]) for f in result["findings"]] == [
        (6, "unknown"),
        (11, "unknown"),
    ]
