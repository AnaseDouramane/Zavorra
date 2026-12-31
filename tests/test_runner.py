import sys
import time

import pytest

from zavorra.runner import Runner


@pytest.fixture
def runner(project):
    project.write("app.py", "def f():\n    return 0\n")
    project.write(
        "test_app.py",
        """
        import app

        def test_f():
            assert app.f() == 0

        def test_other():
            assert app.f() == 0
        """,
    )
    runner = Runner(project.root, sys.executable, [])
    yield runner
    runner.close()


def test_a_version_of_a_file_replaces_the_one_on_disk(project, runner):
    app = project.root / "app.py"
    baseline = runner.baseline([app])
    assert baseline.passed == {"test_app.py::test_f", "test_app.py::test_other"}
    assert runner.passes({app: "def f():\n    return 0.0\n"}, baseline.passed)
    assert runner.failing({app: "def f():\n    return 1\n"}, baseline.passed) == baseline.passed
    assert not runner.passes({app: "import nowhere\n"}, baseline.passed)
    assert project.read("app.py") == "def f():\n    return 0\n"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a limit on memory")
def test_a_loop_that_fills_the_memory_is_stopped(project, runner, monkeypatch):
    monkeypatch.setattr("zavorra.runner.MIN_MEMORY", 500 * 1024**2)
    monkeypatch.setattr("zavorra.runner.MIN_TIMEOUT", 60.0)
    app = project.root / "app.py"
    baseline = runner.baseline([app])
    started = time.monotonic()
    endless = "def f():\n    found = []\n    while True:\n        found.append(bytes(10**7))\n"
    assert not runner.passes({app: endless}, baseline.passed)
    assert time.monotonic() - started < 30


def test_a_function_without_lines_to_judge_is_only_seen_to_run(project, runner):
    project.write(
        "app.py",
        "def f():\n    n = 0\n    return g(n)\n\n\ndef g(n):\n    n = n\n    return n\n\n\n"
        "def h():\n    return 1\n",
    )
    app = project.root / "app.py"
    baseline = runner.baseline([app], judged={app: {2}})
    lines = {line for (_, line), tests in baseline.tests.items() if tests == baseline.passed}
    assert lines == {2, 3, 6}
