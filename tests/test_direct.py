"""Java and C# without the tool that builds them: what is read in its log, and what is built."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from zavorra.languages import csc, javac

MAVEN = """\
[INFO] --- maven-compiler-plugin:3.13.0:compile (default-compile) @ app ---
[DEBUG]   (f) basedir = {here}/app
[DEBUG] {here}/app/src/main/java/a/A.java
[DEBUG] {here}/app/src/main/java/a/B.java
[DEBUG] Command line options:
[DEBUG] -d {here}/app/target/classes -classpath {here}/app/target/classes{sep} \
-sourcepath {here}/app/src/main/java{sep} -g --release 8 -encoding utf-8 -proc:none
[DEBUG] incremental: nothing to say
[INFO] --- maven-compiler-plugin:3.13.0:testCompile (default-testCompile) @ app ---
[DEBUG] {here}/app/src/test/java/a/ATest.java
[DEBUG] Command line options:
[DEBUG] -d {here}/app/target/test-classes \
-classpath {here}/app/target/classes{sep}/m2/junit.jar{sep} \
-sourcepath {here}/app/src/test/java{sep} -g --release 8
[INFO] --- maven-surefire-plugin:3.5.0:test (default-test) @ app ---
[DEBUG]   (s) argLine = @{{argLine}} -Xss640k -Dhere={here}/app
[DEBUG]   (f) basedir = {here}/app
[DEBUG]   (s) workingDirectory = {here}/app
[DEBUG] Using JVM: /jdk/bin/java with Java version 21
[ERROR] Tests run: 3, Failures: 1
\tat a.ATest.fails(ATest.java:3)
"""
REPORT = """\
<testsuite name="a.ATest"><properties>
<property name="surefire.test.class.path"
 value="{here}/app/target/classes{sep}/m2/junit-4.13.2.jar"/>
<property name="java.version" value="21"/><property name="colour" value="{here}/red"/>
</properties><testcase classname="a.ATest" name="works" time="0.1"/></testsuite>
"""


@pytest.fixture
def maven(tmp_path: Path) -> tuple[javac.Direct, Path, str]:
    place = tmp_path / "copy"
    for name in ("main/java/a/A", "main/java/a/B", "test/java/a/ATest"):
        path = place / "app/src" / f"{name}.java"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    direct = javac.Direct()
    said = direct.hear(MAVEN.format(here=place, sep=os.pathsep), place, place)
    report = tmp_path / "TEST-a.ATest.xml"
    report.write_text(REPORT.format(here=place, sep=os.pathsep))
    direct.read_report("app", report, place)
    return direct, place, said


def test_what_maven_says_is_enough_to_do_without(maven: tuple[javac.Direct, Path, str]) -> None:
    direct, place, said = maven
    assert "[DEBUG]" not in said and "at a.ATest" not in said
    assert "[ERROR] Tests run: 3, Failures: 1" in said
    code, tests = direct.compiles.values()
    assert code.sources == {Path("app/src/main/java/a/A.java"), Path("app/src/main/java/a/B.java")}
    assert code.options[:2] == ["-d", "{here}/app/target/classes"]
    assert code.options[-3:] == ["-encoding", "utf-8", "-proc:none"]
    assert tests.sources == {Path("app/src/test/java/a/ATest.java")}
    run = direct.runs["app"]
    assert (run.java, run.main) == ("/jdk/bin/java", "ZvJUnit4")
    assert run.options == ["-Xss640k", "-Dhere={here}/app", "-Dcolour={here}/red"]
    assert run.classpath == ["{here}/app/target/classes", "/m2/junit-4.13.2.jar"]
    assert direct.is_known
    other = place.with_name("other")  # one is enough
    assert direct.hear(MAVEN.format(here=other, sep=os.pathsep), other, other).startswith(
        "[INFO] ---"
    )
    assert direct.hear("", place, place) == "" and len(direct.compiles) == 2


def test_only_what_has_changed_is_compiled(
    maven: tuple[javac.Direct, Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    direct, place, _ = maven
    asked: list[list[str]] = []
    answers: list[list[str] | None] = []

    def compile_(options: list[str]) -> list[str] | None:
        asked.append([Path(part).name for part in options[options.index("--") + 1 :]])
        return answers.pop(0) if answers else []

    monkeypatch.setattr(direct, "_compile", compile_)
    direct.works = True
    classes = place / "app/target/classes/a"
    classes.mkdir(parents=True)
    for name in ("A", "A$1", "AB", "B"):
        (classes / f"{name}.class").touch()
    assert direct.build(place) == ""
    assert asked == [["A.java", "B.java"], ["ATest.java"]]
    asked.clear()
    (classes / "A.class").touch()
    (classes / "AB.class").touch()
    direct.changed(place, [Path("app/src/main/java/a/A.java")])
    wrong = f"[ERROR] {place}/app/src/main/java/a/A.java:[3,1] cannot find symbol"
    answers.append([wrong])
    assert direct.build(place) == wrong
    assert [path.name for path in classes.iterdir()] == ["AB.class"]
    assert direct.build(place) == ""  # what did not compile is not forgotten
    assert direct.build(place) == ""
    assert asked == [["A.java"], ["A.java"]]
    for strange in (None, ["[ERROR] java.lang.IllegalArgumentException: no such option"]):
        direct.works = True
        direct.changed(place, [Path("app/src/main/java/a/B.java")])
        answers.append(strange)
        assert direct.build(place) is None and not direct.works  # it says nothing of the code


def test_what_failed_last_runs_first(maven: tuple[javac.Direct, Path, str]) -> None:
    direct, _, _ = maven
    direct.seconds = {"a.Slow": 5.0, "a.Quick": 0.1, "a.Usual": 1.0}
    first = [("a.Slow", "Inner.adds(int, String)[2]"), ("a.Slow", "two words"), ("b.No", "gone")]
    assert [*direct._in_order(["a.Usual", "a.Slow", "a.Quick"], first)] == [
        "a.Slow$Inner#adds", "a.Slow", "a.Quick", "a.Usual",
    ]  # fmt: skip


def test_maven_stays_for_what_goes_otherwise_without() -> None:
    direct = javac.Direct()
    direct.compare({"A": {"one", "two"}, "B": {"three"}}, {"A": {"one"}, "B": {"three", "four"}})
    assert direct.works and direct.slow == {"A"}
    direct.compare({"A": {"one"}}, {})
    assert not direct.works


CSC = """\
     1>CoreCompile:
         /sdk/Roslyn/bincore/csc /noconfig /unsafe- /define:A;B /reference:/packs/System.dll \
/out:obj/Debug/net8.0/Lib.dll /refout:obj/Debug/net8.0/refint/Lib.dll "My Code.cs" ZavorraProbe.cs
         Compilation request Lib (net8.0), PathToTool=/sdk/Roslyn/bincore/csc
         /sdk/Roslyn/bincore/csc /noconfig /out:obj/Debug/net6.0/Lib.dll "My Code.cs"
         Compilation request Lib (net6.0), PathToTool=/sdk/Roslyn/bincore/csc
         /sdk/Roslyn/bincore/csc /noconfig /out:obj/Debug/net8.0/Other.dll Other.cs
         Compilation request Other (net8.0), PathToTool=/sdk/Roslyn/bincore/csc
         /usr/bin/dotnet exec "/sdk/Roslyn/bincore/csc.dll" /noconfig \
/reference:{here}/src/Lib/obj/Debug/net8.0/ref/Lib.dll \
/out:obj/Debug/net8.0/Lib.Tests.dll Tests.cs
         Compilation request Lib.Tests, PathToTool=/sdk/Roslyn/bincore/csc.dll
"""
LIB, TESTS = "src/Lib/obj/Debug/net8.0", "tests/Lib.Tests/obj/Debug/net8.0"
BIN = "tests/Lib.Tests/bin/Debug/net8.0"


def put(place: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (place / name).parent.mkdir(parents=True, exist_ok=True)
        (place / name).write_text(text)


@pytest.fixture
def msbuild(tmp_path: Path) -> tuple[csc.Direct, Path]:
    place = tmp_path / "copy"
    put(place, {
        "src/Lib/My Code.cs": "", "src/Other/Other.cs": "", "tests/Lib.Tests/Tests.cs": "",
        f"{LIB}/Lib.dll": "1", f"{LIB}/refint/Lib.dll": "r1", f"{LIB}/ref/Lib.dll": "r1",
        "src/Lib/obj/Debug/net6.0/Lib.dll": "6", "src/Other/obj/Debug/net8.0/Other.dll": "o",
        "src/Lib/bin/Debug/net8.0/Lib.dll": "1", "src/Lib/bin/Debug/net6.0/Lib.dll": "6",
        f"{TESTS}/Lib.Tests.dll": "t1", f"{BIN}/Lib.Tests.dll": "t1", f"{BIN}/Lib.dll": "1",
    })  # fmt: skip
    direct = csc.Direct(tmp_path, "pipe")
    projects = ["src/Lib/Lib.csproj", "src/Other/Other.csproj", "tests/Lib.Tests/Lib.Tests.csproj"]
    direct.hear(place, CSC.format(here=place), projects)
    return direct, place


def test_the_log_of_msbuild_tells_how_all_compiles(msbuild: tuple[csc.Direct, Path]) -> None:
    direct, place = msbuild
    assert [call.out for call in direct.calls] == [
        f"{LIB}/Lib.dll", "src/Lib/obj/Debug/net6.0/Lib.dll",
        "src/Other/obj/Debug/net8.0/Other.dll", f"{TESTS}/Lib.Tests.dll",
    ]  # fmt: skip
    assert direct.keep(place, [f"{BIN}/Lib.Tests.dll"])
    library, tests = direct.calls
    assert library.sources == {Path("src/Lib/My Code.cs")}
    assert library.options[-1] == '"My Code.cs"' and "/define:A;B" in library.options
    assert library.outer == f"{LIB}/ref/Lib.dll"
    assert sorted(library.everywhere) == ["src/Lib/bin/Debug/net8.0/Lib.dll", f"{BIN}/Lib.dll"]
    assert tests.needs == {f"{LIB}/ref/Lib.dll"}
    assert f"/reference:{{here}}/{LIB}/ref/Lib.dll" in tests.options
    assert direct.seeds(direct.root) == (
        "src/Lib/bin", "src/Lib/obj", "tests/Lib.Tests/bin", "tests/Lib.Tests/obj",
    )  # fmt: skip
    assert not csc.Direct(direct.root, "pipe").keep(place, [f"{BIN}/Lib.Tests.dll"])


def test_a_library_is_put_where_the_tests_take_it(
    msbuild: tuple[csc.Direct, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    direct, place = msbuild
    assert direct.keep(place, [f"{BIN}/Lib.Tests.dll"])
    asked: list[str] = []
    makes = {"Lib.dll": ("2", "r1"), "Lib.Tests.dll": ("t1", "")}
    said = {"Lib.dll": (0, "")}

    def compile_(here: Path, call: csc.Compile) -> tuple[int, str]:
        name = Path(call.out).name
        asked.append(name)
        code, log = said.get(name, (0, ""))
        if not code:
            (here / call.out).write_text(makes[name][0])
            if call.inner:
                (here / call.inner).write_text(makes[name][1])
        return code, log

    monkeypatch.setattr(direct, "_compile", compile_)
    direct.works = True
    assert direct.build(place) == "" and asked == ["Lib.dll", "Lib.Tests.dll"]  # it is a new copy
    assert (place / BIN / "Lib.dll").read_text() == "2"
    asked.clear()
    direct.built(place.with_name("other"))
    assert direct.build(place) == direct.build(place.with_name("other")) == "" and asked == []
    source = Path("src/Lib/My Code.cs")
    direct.changed(place, [source])
    assert direct.build(place) == "" and asked == ["Lib.dll"]  # the others see no change
    makes["Lib.dll"] = ("3", "r3")
    direct.changed(place, [source])
    assert direct.build(place) == "" and asked[1:] == ["Lib.dll", "Lib.Tests.dll"]
    assert (place / LIB / "ref/Lib.dll").read_text() == "r3"
    wrong = f"{place}/src/Lib/My Code.cs(3,9): error CS0103: The name 'x' does not exist"
    said["Lib.dll"] = (1, wrong)
    direct.changed(place, [source])
    assert direct.build(place) == wrong == direct.build(place)  # and it is not forgotten
    said["Lib.dll"] = (1, "error CS2001: Source file could not be found")
    assert direct.build(place) is None and not direct.works  # it says nothing of the code
    direct.forget(place)
    assert not (place / LIB / "Lib.dll").exists() and not (place / TESTS / "Lib.Tests.dll").exists()
