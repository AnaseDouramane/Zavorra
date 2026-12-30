import pytest

from zavorra.changes import is_test_file, read_change
from zavorra.errors import ZavorraError


def added(change):
    return {f.name: sorted(f.added) for f in change.files}


def test_uncommitted_changes_and_new_files(project):
    project.write("app.py", "a = 1\nb = 2\nc = 3\n")
    project.commit()
    project.write("app.py", "a = 1\nb = 20\nc = 3\nd = 4\n")
    project.write("new.py", "x = 1\n")
    change = read_change(project.root)
    assert added(change) == {"app.py": [2, 4], "new.py": [1, 2]}
    assert change.files[0].hunks[0].old == ("b = 2",)


def test_lines_that_look_like_diff_headers(project):
    project.write("app.py", 'a = """\n-- x\n"""\n')
    project.commit()
    project.write("app.py", 'a = """\n++ y\n"""\nb = 1\n')
    file = read_change(project.root).files[0]
    assert sorted(file.added) == [2, 4]
    assert file.hunks[0].old == ("-- x",)


def test_clean_tree_judges_the_branch_then_the_last_commit(project):
    project.write("app.py", "a = 1\n")
    project.commit()
    project.write("app.py", "a = 1\nb = 1\n")
    project.commit()
    assert read_change(project.root).description == "in the last commit"
    project.git("checkout", "-q", "-b", "feature")
    project.write("app.py", "a = 1\nb = 1\nc = 1\n")
    project.commit()
    change = read_change(project.root)
    assert change.description == "since main"
    assert added(change) == {"app.py": [3]}


def test_a_renamed_file_keeps_its_history(project):
    project.write("old.py", "".join(f"a{n} = {n}\n" for n in range(20)))
    project.commit()
    project.git("mv", "old.py", "new.py")
    project.write("new.py", "".join(f"a{n} = {n}\n" for n in range(21)))
    assert added(read_change(project.root)) == {"new.py": [21]}


def test_unknown_base(project):
    project.write("app.py", "a = 1\n")
    project.commit()
    with pytest.raises(ZavorraError, match="nowhere"):
        read_change(project.root, "nowhere")


def test_outside_git(tmp_path):
    with pytest.raises(ZavorraError, match="git"):
        read_change(tmp_path)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("tests/helpers.py", True),
        ("src/pkg/test_x.py", True),
        ("conftest.py", True),
        ("src/pkg/latest.py", False),
        ("src/contest.py", False),
    ],
)
def test_test_files(name, expected):
    assert is_test_file(name) is expected
