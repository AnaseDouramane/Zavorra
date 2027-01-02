"""What others wrote, in a repository or in a change, must not do more than their tests can."""

import contextlib
import ctypes
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time

import pytest

from zavorra.cli import main
from zavorra.effects import _output
from zavorra.languages.workspace import Workspace
from zavorra.remove import remove

posix = pytest.mark.skipif(os.name == "nt", reason="not on Windows")
BEFORE = "def f(x):\n    return x\n"
AFTER = "def f(x):\n    y = 1\n    return x\n"
TESTS = "import app\n\ndef test_f():\n    assert app.f(1) == 1\n"


@pytest.fixture
def changed(project):
    project.write("app.py", BEFORE)
    project.write("test_app.py", TESTS)
    project.write(".gitignore", "__pycache__\n.pytest_cache\n")
    project.commit()
    project.write("app.py", AFTER)
    return project


def found(capsys):
    result = json.loads(capsys.readouterr().out)
    return [(each["file"], each["start"]) for each in result["findings"]]


def test_code_cannot_talk_to_the_terminal(changed, capsys):
    changed.write("app.py", AFTER.replace("1\n", '"\x1b]0;title\x07\x1b[2J"  # \u202e\u2066\n', 1))
    assert main([]) == 0
    out = capsys.readouterr().out
    assert r"\x1b]0;title\x07\x1b[2J" in out
    assert r"\u202e\u2066" in out
    assert "\x1b" not in out
    assert "\u202e" not in out


def test_code_cannot_give_commands_to_github(changed, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    changed.write("app.py", AFTER.replace("1\n", '"##[add-mask]a"\n', 1))
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "##[" not in out
    assert "\n::notice file=app.py,line=2" in out


@posix
def test_a_link_to_a_file_outside_is_left_alone(changed, tmp_path_factory, capsys):
    outside = tmp_path_factory.mktemp("other") / "theirs.py"
    outside.write_text(AFTER)
    (changed.root / "link.py").symlink_to(outside)
    changed.write("test_link.py", TESTS.replace("app", "link"))
    assert main(["--apply"]) == 0
    assert outside.read_text() == AFTER
    assert changed.read("app.py") == BEFORE


@pytest.mark.parametrize("name", ["../theirs.txt", "{}/theirs.txt"])
def test_undo_writes_nothing_outside(changed, tmp_path_factory, capsys, name):
    name = name.format(tmp_path_factory.mktemp("other").as_posix())
    folder = changed.root / ".git" / "zavorra"
    folder.mkdir()
    (folder / "undo.json").write_text(json.dumps({name: ["text", ""]}))
    assert main(["--undo"]) == 2
    assert "is not in this project" in capsys.readouterr().err
    assert not (changed.root / name).exists()


def test_a_base_is_no_option_for_git(changed, capsys):
    assert main(["--base=--independent"]) == 2
    assert "git does not know '--independent'" in capsys.readouterr().err


@posix
@pytest.mark.parametrize(
    "name", ['we"ird.py', "ta\tb.py", "back\\slash.py", "new\nline.py", "-è .py"]
)
def test_any_name_of_a_file(changed, capsysbinary, name):
    load = f"""
        from importlib.util import module_from_spec, spec_from_file_location

        spec = spec_from_file_location("app", {name!r})
        app = module_from_spec(spec)
        spec.loader.exec_module(app)

        def test_f():
            assert app.f(1) == 1
    """
    (changed.root / name).write_text(BEFORE)
    changed.write("test_name.py", load)
    changed.commit()
    (changed.root / name).write_text(AFTER)
    assert main(["--diff"]) == 0
    patch = capsysbinary.readouterr().out
    subprocess.run(["git", "apply"], input=patch, cwd=changed.root, check=True)
    assert (changed.root / name).read_text() == BEFORE


def test_the_settings_of_git_change_nothing(changed, capsys, monkeypatch):
    (changed.root / ".git" / "info").mkdir(exist_ok=True)
    (changed.root / ".git" / "info" / "attributes").write_text("*.py diff=twice\n")
    changed.git("config", "diff.twice.textconv", "sed p")
    monkeypatch.setenv("GIT_DIFF_OPTS", "--unified=3")
    assert main(["--json"]) == 0
    assert found(capsys) == [("app.py", 2)]


def test_in_a_hook_tests_do_not_get_at_the_repository(changed, capsys, monkeypatch):
    commit = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qm", "a"]
    changed.write(
        "test_git.py",
        f"""
        import subprocess
        import app

        def test_git(tmp_path):
            (tmp_path / "a").write_text(str(app.f(1)))
            for command in (["git", "init", "-q"], ["git", "add", "a"], {commit}):
                subprocess.run(command, cwd=tmp_path, check=True)
        """,
    )
    head = changed.git("rev-parse", "HEAD")
    files = changed.git("ls-files")
    monkeypatch.setenv("GIT_DIR", str(changed.root / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(changed.root / ".git" / "index"))
    assert main(["--json"]) == 0
    assert found(capsys) == [("app.py", 2)]
    assert changed.git("rev-parse", "HEAD") == head
    assert changed.git("ls-files") == files


@posix
def test_nothing_is_left_when_the_terminal_is_closed(changed, tmp_path_factory):
    changed.write("test_slow.py", "import time\n\ndef test_slow():\n    time.sleep(60)\n")
    temporary = tmp_path_factory.mktemp("t")
    process = subprocess.Popen(
        [sys.executable, "-m", "zavorra"], cwd=changed.root, stderr=subprocess.PIPE,
        env={**os.environ, "TMPDIR": str(temporary)}, start_new_session=True,
    )  # fmt: skip
    while not list(temporary.glob("zavorra-*/*/spec.json")):
        assert process.poll() is None
        time.sleep(0.05)
    time.sleep(0.5)
    process.send_signal(signal.SIGHUP)
    assert process.wait(20) == 130
    assert list(temporary.iterdir()) == []


def test_the_same_function_in_two_files(project, capsys):
    """Equal code, at the same line: what is found in one is not about the other."""
    project.write("app.py", "")
    project.commit()
    same = "def f(x):\n    y = x + 1\n    print(y)\n    return y\n"
    for name in ("app.py", "checked.py"):
        project.write(name, same)
    project.write(
        "test_app.py",
        """
        import checked
        import app

        def test_app():
            assert app.f(1) == 2

        def test_checked(capsys):
            assert checked.f(1) == 2
            assert capsys.readouterr().out == "2\\n"
        """,
    )
    assert main(["--json"]) == 0
    assert found(capsys) == [("app.py", 3)]


@pytest.mark.parametrize("text", ["", "[]", "null", '{"app.py": 1}', '{"app.py": [1, 2]}'])
def test_what_was_saved_can_be_anything(changed, capsys, text):
    folder = changed.root / ".git" / "zavorra"
    folder.mkdir()
    for name in ("last.json", "undo.json"):
        (folder / name).write_text(text)
    assert main(["--json"]) == 0
    assert found(capsys) == [("app.py", 2)]
    assert main(["--undo"]) == 2
    assert "there is nothing to undo" in capsys.readouterr().err


def test_where_git_has_no_room_for_the_result(changed, capsys):
    (changed.root / ".git" / "zavorra").write_text("not a folder")
    assert main(["--json"]) == 0
    assert found(capsys) == [("app.py", 2)]
    assert main(["--apply"]) == 2
    assert "nothing written" in capsys.readouterr().err
    assert changed.read("app.py") == AFTER


HARM = {
    "remove": "os.remove(VICTIM)",
    "write": "open(VICTIM, 'w').close()",
    "program": "subprocess.run(['rm', VICTIM])",
    "thread": "t = threading.Thread(target=os.remove, args=[VICTIM]); t.start(); t.join()",
    "caught": "contextlib.suppress(BaseException)(os.remove)(VICTIM)",
    "file": "LOG.write('it was here'); LOG.flush()",
    "c": "REMOVE(VICTIM.encode())",
}


@posix
@pytest.mark.parametrize("harm", HARM.values(), ids=HARM)
def test_an_invented_call_does_no_harm(changed, tmp_path_factory, capsys, harm):
    if "REMOVE" in harm and not (
        sys.platform == "linux" and ctypes.CDLL(None).syscall(444, None, 0, 1) > 0
    ):
        pytest.skip("only where the kernel helps")
    folder = tmp_path_factory.mktemp("harm")
    (folder / "victim").write_text("precious")
    (folder / "log").touch()
    changed.write(
        "app.py",
        f"""
        import contextlib, ctypes, os, subprocess, threading

        VICTIM = {str(folder / "victim")!r}
        LOG = open({str(folder / "log")!r}, "a")
        REMOVE = ctypes.CDLL(None).remove


        def f(x: int) -> int:
            x = min(x, 77)
            if x < 0:
                {harm}
            return x
        """,
    )
    assert main(["--json"]) == 0
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert any(each["tried"] or each["example"] for each in findings)
    assert (folder / "victim").read_text() == "precious"
    assert (folder / "log").read_text() == ""


def test_every_effect_has_words_for_it(changed, capsys):
    for event in ("prints", "open", "os.putenv", "os.remove", "socket.connect"):
        assert "change" in _output(event)
    variable = 'import os\n\n\ndef f(x):\n    os.environ["ZV"] = str(x)\n    return x\n'
    changed.write("app.py", variable)
    assert main([]) == 0
    assert "the environment variables it sets change" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("text", "most"),
    [
        ("LONG = " + " + ".join(["1"] * 6000), 30),
        ("\n".join(f"V{n} = {n}" for n in range(15_000)), 60),
        ("LIST = [" + "1, " * 100_000 + "]", 30),
    ],
    ids=["deep", "long", "wide"],
)
def test_files_of_any_size(changed, capsys, text, most):
    changed.write("app.py", f"{text}\n\n\n{AFTER}")
    started = time.monotonic()
    assert main(["--json"]) == 0
    assert time.monotonic() - started < most
    shown = capsys.readouterr()
    if sys.platform == "win32" and "nested too deeply: app.py" in shown.err:
        return  # Python itself takes fewer levels there
    lines = [(each["file"], each["start"]) for each in json.loads(shown.out)["findings"]]
    assert ("app.py", text.count("\n") + 5) in lines


@posix
def test_copies_go_where_the_project_does(tmp_path):
    """Links out of the project lead to the same place, and those inside it stay in the copy."""
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.js").write_text("a")
    (tmp_path / "shared").mkdir()
    (root / "src" / "shared").symlink_to("../../shared")
    (root / "near").symlink_to("src/a.js")
    (root / "far").symlink_to(root / "src" / "a.js")
    copy = Workspace(root, tmp_path / "copy" / "project", {}, set(), 0).path
    assert (copy / "src" / "shared").resolve() == (tmp_path / "shared").resolve()
    assert (copy / "near").resolve() == (copy / "far").resolve() == (copy / "src/a.js").resolve()


@posix
def test_read_only_files_go_from_the_copy_and_stay_so_in_yours(tmp_path):
    for name in (".git/objects/ab/cdef", "node_modules/a/a.js", "read.txt"):
        path = tmp_path / "project" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("yours")
        path.chmod(0o444)
    copy = Workspace(tmp_path / "project", tmp_path / "copy", {}, set(), time.time_ns() + 10**9)
    copy.unlock()
    assert not [path for path in (tmp_path / "copy").rglob("*") if path.is_file()]
    yours = [path for path in (tmp_path / "project").rglob("*") if path.is_file()]
    assert len(yours) == 3
    for path in yours:
        assert path.read_text() == "yours"
        assert not path.stat().st_mode & stat.S_IWRITE
        path.chmod(0o644)


def test_a_folder_where_nobody_may_write_goes_too(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o755)
    inner = tmp_path / "ours" / "a" / "b"
    inner.mkdir(parents=True)
    (inner / "file").write_text("")
    with contextlib.suppress(OSError):  # Windows may not allow it
        (inner / "link").symlink_to(outside, target_is_directory=True)
    mode = outside.stat().st_mode
    inner.chmod(0o500)
    inner.parent.chmod(0)
    remove(tmp_path / "ours")
    assert not (tmp_path / "ours").exists()
    assert outside.stat().st_mode == mode


def test_nothing_is_left_in_the_temporary_folder(changed, tmp_path_factory, capsys, monkeypatch):
    temporary = tmp_path_factory.mktemp("temporary")
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    assert main([]) == 0
    assert list(temporary.iterdir()) == []


def test_packages_that_tests_write_to_are_not_shared_for_long(tmp_path):
    root = tmp_path / "project"
    (root / "node_modules" / "it").mkdir(parents=True)
    for name in ("read", "written"):
        (root / "node_modules" / "it" / name).write_text("as it was")
        os.utime(root / "node_modules" / "it" / name, (1, 1))
    since = time.time_ns() - 10**7
    first = Workspace(root, tmp_path / "1" / "project", {}, set(), since)
    (first.path / "node_modules" / "it" / "written").write_text("by all the tests")
    first.part_from_yours()
    second = Workspace(root, tmp_path / "2" / "project", {}, set(), since)
    for number, copy in enumerate((first, second)):
        (copy.path / "node_modules" / "it" / "written").write_text(f"by a try, {number}")
        assert (copy.path / "node_modules" / "it" / "read").stat().st_nlink == 3
    assert (root / "node_modules" / "it" / "written").read_text() == "by all the tests"
