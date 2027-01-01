import json
import subprocess
import sys
import threading
import time

import pytest

from zavorra.cli import main

BEFORE = """
    def total(items):
        return sum(items)
"""
AFTER = """
    def total(items, discount=0):
        if items is None:
            return 0
        try:
            amount = sum(items)
        except TypeError:
            return 0
        if discount:
            amount -= discount
        return amount


    def unused():
        return helper()


    def helper():
        return 1
"""
TESTS = """
    from app import total

    def test_total():
        assert total([1, 2]) == 3

    def test_discount():
        assert total([1, 2], discount=1) == 2
"""


@pytest.fixture
def changed(project):
    project.write("app.py", BEFORE)
    project.commit()
    project.write("app.py", AFTER)
    project.write("test_app.py", TESTS)
    return project


def test_report(changed, capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "def unused():" in out
    assert "def helper():" in out
    assert "all 2 tests still pass" in out
    assert "amount -= discount" not in out


def test_nothing_on_disk_changes_without_apply(changed, capsys):
    before = changed.read("app.py")
    main(["--json"])
    assert changed.read("app.py") == before
    result = json.loads(capsys.readouterr().out)
    assert result["unneeded_lines"] == sum(f["lines"] for f in result["findings"]) == 10
    assert result["judged_lines"] == 12


def test_apply_leaves_a_project_whose_tests_pass(changed, capsys):
    assert main(["--apply"]) == 0
    assert changed.read("app.py") == (
        "def total(items, discount=0):\n"
        "    amount = sum(items)\n"
        "    amount -= discount\n"
        "    return amount\n"
    )
    done = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=changed.root, check=False)
    assert done.returncode == 0
    main([])
    assert "needed by a test" in capsys.readouterr().out


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_diff_applies(project, newline):
    before = "def f():\n    return 'è 漢'\n\x0c\n"
    unused = "\ndef unused():\n    return 'è 漢'\n"
    project.write("app.py", before.replace("\n", newline))
    project.write("test_app.py", "from app import f\n\ndef test_f():\n    assert f()\n")
    project.commit()
    project.write("app.py", (before + unused).replace("\n", newline))
    command = [sys.executable, "-m", "zavorra", "--diff"]
    patch = subprocess.run(command, cwd=project.root, check=True, stdout=subprocess.PIPE).stdout
    subprocess.run(["git", "apply", "-"], input=patch, cwd=project.root, check=True)
    assert "unused" not in project.read("app.py")
    assert project.read("app.py").startswith("def f():")


def test_fail_over(changed):
    assert main(["--fail-over", "50"]) == 1
    assert main(["--fail-over", "90"]) == 0


def test_a_test_only_the_full_run_reaches_keeps_its_code(project):
    """`test_registry` never runs `plugin`, but fails when it is not there."""
    project.write("app.py", "names = []\n")
    project.commit()
    project.write(
        "app.py",
        """
        names = []


        def plugin():
            return 1


        def other():
            return 2
        """,
    )
    project.write("test_a.py", "import app\n\ndef test_a():\n    assert app.names == []\n")
    project.write("test_b.py", "import app\n\ndef test_b():\n    assert hasattr(app, 'plugin')\n")
    main(["--apply"])
    text = project.read("app.py")
    assert "def plugin" in text
    assert "def other" not in text


def test_failing_tests_do_not_judge(changed, capsys):
    changed.write(
        "test_broken.py",
        """
        import pytest

        def test_broken():
            assert False

        @pytest.mark.skip
        def test_skipped():
            pass
        """,
    )
    assert main([]) == 0
    printed = capsys.readouterr()
    assert "all 2 tests" in printed.out
    assert "1 skipped and 1 failed" in printed.err
    assert "But a test fails with nothing taken out" in printed.out


def test_an_endless_loop_counts_as_a_failure(project, monkeypatch, capsys):
    project.write("app.py", "def f():\n    return 0\n")
    project.commit()
    project.write(
        "app.py",
        """
        def f():
            n = 3
            while n:
                n -= 1
            return n
        """,
    )
    project.write("test_app.py", "from app import f\n\ndef test_f():\n    assert f() == 0\n")
    monkeypatch.setattr("zavorra.runner.MIN_TIMEOUT", 3.0)
    main([])  # without `n -= 1` the loop never ends, without the loop f returns 3
    assert "All 3 lines" in capsys.readouterr().out


def test_code_run_by_a_child_process(project, capsys):
    project.write("app.py", "")
    project.commit()
    project.write("app.py", "import sys\n\ndef f():\n    print(1)\n\nif sys.argv[1:]:\n    f()\n")
    project.write(
        "test_app.py",
        """
        import subprocess, sys

        def test_f():
            assert subprocess.check_output([sys.executable, "-c", "import app; app.f()"])
        """,
    )
    main(["--json"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert "print(1)" not in str(findings)
    assert "def f():" not in str(findings)


@pytest.mark.parametrize("name", ["test_none.py"])
def test_no_passing_test(project, capsys, name):
    project.write("app.py", "a = 1\n")
    project.commit()
    project.write("app.py", "a = 1\nb = 2\n")
    project.write(name, "")
    assert main([]) == 2
    assert "no test passes" in capsys.readouterr().err


def test_tests_that_import_something_else(project, capsys):
    project.write("app.py", "a = 1\n")
    project.commit()
    project.write("app.py", "a = 1\nb = 2\n")
    project.write("test_app.py", "def test_a():\n    pass\n")
    assert main([]) == 2
    assert "editable" in capsys.readouterr().err


def test_no_python_change(project, capsys):
    project.write("app.py", "a = 1\n")
    project.commit()
    project.write("notes.txt", "x")
    project.commit()
    assert main([]) == 0
    assert "adds no code" in capsys.readouterr().err


def test_pytest_arguments(changed, capsys):
    main(["--json", "--", "-k", "test_total"])
    result = json.loads(capsys.readouterr().out)
    assert result["tests"] == 1
    assert any("discount" in f["code"] for f in result["findings"])


def judged(capsys):
    main(["--json"])
    return json.loads(capsys.readouterr().out)["judged_lines"]


def test_annotations_are_not_judged(project, capsys):
    project.write("app.py", "def f(x):\n    return x\n\n\ndef g(x):\n    return x\n")
    project.commit()
    project.write(
        "app.py",
        "def f(x: int) -> int:\n    return x\n\n\n"
        "def g(\n    x: int,\n):\n    return x\n\n\na = 1\n",
    )
    project.write("test_app.py", "from app import f, g\n\ndef test_f():\n    assert f(g(1)) == 1\n")
    assert judged(capsys) == 1


def test_moved_code_is_not_judged(project, capsys):
    function = "def f(x):\n    y = x\n    return y\n"
    project.write("app.py", "a = 1\n\n\n" + function)
    project.write("gone.py", function.replace("f(", "g("))
    project.commit()
    project.write("app.py", "a = 1\n")
    (project.root / "gone.py").unlink()
    project.write("new.py", function + "\n\n" + function.replace("f(", "g(") + "\n\nb = 1\n")
    project.write("test_app.py", "from new import f\n\ndef test_f():\n    assert f(1) == 1\n")
    assert judged(capsys) == 1


def test_a_copy_is_not_moved_code(project, capsys):
    project.write("app.py", "def f(x):\n    y = x\n    return y\n")
    project.write("test_app.py", "from app import f\n\ndef test_f():\n    assert f(1) == 1\n")
    project.commit()
    project.write("other.py", "def same(x):\n    y = x\n    return y\n")
    project.write("app.py", project.read("app.py") + "\n\n" + project.read("other.py"))
    (project.root / "other.py").unlink()
    main([])
    assert "def same(x):" in capsys.readouterr().out


def test_edits_are_left_alone(project, capsys):
    project.write("app.py", "def f(x):\n    return x\n\n\ndef g():\n    return 1\n")
    project.commit()
    project.write("app.py", "def f(x, y=1):\n    return x * y\n\n\ndef g():\n    return 1\n")
    project.write("test_app.py", "from app import g\n\ndef test_g():\n    assert g() == 1\n")
    assert main([]) == 0
    assert "adds no code" in capsys.readouterr().err


def test_a_second_look_is_immediate_and_apply_uses_it(changed, capsys, monkeypatch):
    changed.write("other.txt", "not ignored, and part of the state\n")
    main([])
    first = capsys.readouterr().out
    monkeypatch.setattr("zavorra.cli._search", None)  # nothing to search again
    main([])
    assert capsys.readouterr().out == first
    before = changed.read("app.py")
    assert main(["--apply"]) == 0
    assert "unused" not in changed.read("app.py")
    assert main(["--undo"]) == 0
    assert changed.read("app.py") == before
    assert main(["--undo"]) == 2
    assert "nothing to undo" in capsys.readouterr().err


def test_undo_does_not_touch_what_changed_since(changed, capsys):
    main(["--apply"])
    changed.write("app.py", changed.read("app.py") + "\n\nlater = 1\n")
    assert main(["--undo"]) == 2
    assert "later = 1" in changed.read("app.py")
    assert "changed since then" in capsys.readouterr().err


@pytest.mark.parametrize("different", ["app.py", "test_app.py", "other.txt", "--fresh"])
def test_any_change_is_looked_at_again(changed, capsys, different):
    main([])
    if different != "--fresh":
        path = changed.root / different
        text = changed.read(different) if path.exists() else ""
        changed.write(different, text + "\n# more\n")
    capsys.readouterr()
    main(["--fresh"] if different == "--fresh" else [])
    assert "nothing changed" not in capsys.readouterr().err


class EarlyTimer(threading.Thread):
    """Goes off as soon as something was found, however fast the machine is."""

    def __init__(self, seconds, stop):
        super().__init__(daemon=True)
        assert 200 < seconds < 240
        self.stop = stop

    def run(self):
        while not self.stop.__self__._search.accepted:
            time.sleep(0.01)
        self.stop()

    def cancel(self):
        pass


def test_a_time_limit_gives_what_was_found_until_then(project, capsys, monkeypatch):
    monkeypatch.setattr("zavorra.cli.threading.Timer", EarlyTimer)
    project.write("app.py", "names = []\n")
    project.commit()
    count = 12
    # No test runs the first function: that goes at once. The others take longer.
    slow = "".join(f"\n\ndef f{n}(x):\n    y = x\n    return y\n" for n in range(count))
    project.write("app.py", f"names = []\n\n\ndef unused():\n    return 1\n{slow}")
    project.write(
        "test_app.py",
        "import time\nimport app\nimport pytest\n\n@pytest.mark.parametrize('n', range(12))\n"
        "def test(n):\n    time.sleep(0.25)\n    assert getattr(app, f'f{n}')(n) == n\n",
    )
    assert main(["--json", "--minutes", "5", "-j", "2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["complete"] is False
    assert "def unused():" in [finding["code"] for finding in result["findings"]]


def test_annotations_in_github_actions(changed, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    main([])
    out = capsys.readouterr().out
    assert "::notice file=app.py,line=13,endLine=14,title=No test needs this::" in out
