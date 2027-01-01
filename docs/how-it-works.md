# How it works

1. **What was added.** git says which lines are new. Those that are an old line edited or
   indented differently do not count: a refactoring should pass the same tests. Test files
   are never judged: they are the judges.

2. **What is worth judging.** Lines that no test could care about are left out: comments,
   docstrings, type annotations, `@overload`, `TYPE_CHECKING` blocks, `assert`, logging calls, code
   that was only moved or laid out differently. Zavorra compares syntax trees to tell, so
   a reformatted function counts for nothing. Code for another Python version, another
   system or a missing package is left out too, since one run sees only one of them, and so
   are files that no test imports. Zavorra names those files.

3. **Pieces.** The rest is split along the syntax tree into things a person could delete:
   a function, a statement, an `except`, an `else`, the `try:` around some code.

4. **One run with everything.** All tests run once on the change as it is. Zavorra notes
   which test runs which lines of the functions that changed, also in other processes that the
   test starts. Tests that fail here have no say later.

5. **Taking pieces out.** Groups of pieces are taken out and the tests that reach them
   run, those that failed last time first. A group that breaks a test is split in two, and
   again, down to single pieces; a piece that cannot go is replaced by the pieces inside it.
   Nothing goes while something that stays still uses its name, even where no test gets.
   This is [delta debugging](https://www.debuggingbook.org/html/DeltaDebugger.html), on syntax
   instead of text.

6. **Tests that fail anyway.** A test that made a group fail runs once more with nothing
   taken out. If it fails there too, because it needs another test before it or has another
   name each time, it does not count against a piece.

7. **A shake.** The tests that reach the lines that are gone run up to eight more times, each
   time with other random numbers. A test that passes only now and then without a line needs
   that line.

8. **One last run, twice.** Every test runs on what is left, in a normal pytest process that
   has nothing to do with the tries before. At the same time, those that reach the lines that
   are gone run with another hash seed, so that sets have another order. If one fails, the
   pieces it needs go back, and everything runs again. The result you see has always passed all
   of them, except those that do not pass every time, which Zavorra names.

9. **What each piece did.** The tests that reach a piece run with it and without it, and
   Zavorra compares all that the function around it did: what it returned, raised or yielded,
   how it left its arguments, attributes and globals, what the test printed, logged and
   wrote to files. With the piece there they run twice, and what differs between those two
   runs, such as the time, says nothing. The number of lines and calls tells whether the piece
   only saved work. For a function, a class or a constant, Zavorra looks for its name in the
   whole project.

10. **A call in which it matters.** When a test calls the function that a piece is in, everything
    the function needs is there. So that is the moment to call it with something else: a
    constant from the code around the piece, `None`, an empty list, what another call had, an
    object with another attribute. Each call happens in two forks of the process, with the piece
    and without it. The first that ends in another way, twice, is what you see. A call
    that the function was not made for, so that even with the piece there Python itself raises
    a `TypeError`, does not count. In these forks nothing can write files, start programs or open
    connections, and there are 1.5 seconds for each piece.

11. **With `--apply`, one more run**, on the files as they now are on the disk. If a test
    fails, Zavorra puts your files back and tells you which.

## Why it is fast

Starting Python, importing a project and collecting its tests takes longer than most tests.
On Linux and macOS, Zavorra does that once and keeps the process: each try is a fork of it, with
other code in the functions that changed, and takes some hundredths of a second. For code outside
functions there is a second process, which has only imported pytest and the packages the project
uses. Where a fork is not possible, or gives a test another result than a new process
does, Zavorra starts a new process instead. The last run never uses forks.

Taking a line out can make a loop endless. Each test has a limit of its own, taken from how
long it needed before, so that such a try costs little; on Linux there is one on memory too.

## Other languages

Steps 1 to 8 and 11 are the same for every language. In place of Python's own tools:

- **Pieces** come from [tree-sitter](https://tree-sitter.github.io/), with one short description
  for each language: what its statements, functions, branches and `try` are called.
- **Which test runs which lines**: one run has a small call before each statement that was added,
  which writes down that it ran, and in which test. Zavorra puts it into the syntax tree, so
  there is no coverage tool to install.
- **The tests run in copies** of the project, in the temporary folder, with the project's own
  tool. Only those that reach a piece run, and the ones that have just failed go first. They
  have a limit on time and, on Linux, on memory, both taken from what they needed before; and a
  temporary folder of their own, so that tests that are stopped halfway leave nothing in yours.
- **The compiler counts as a test**: `tsc`, `go vet`, `cargo check`, the build in Java and C#. If
  it has errors before anything is taken out, only new ones count. A try builds no more than it
  needs: with Maven what has changed, in C# the projects with tests, for one version of .NET and
  without analyzers. The last run builds everything again, and if that fails, lines go back.
  When a build fails because a name is missing, or is not used any more, Zavorra remembers which
  lines that takes, and does not build the same mistake again.
- **Names**: where no compiler looks for them (Python, JavaScript, PHP, Ruby), Zavorra does. A
  function that untested code of the project calls stays, and so does a variable that
  something still reads.

## Your files are not touched

With Python, a version of the code without some lines never exists on disk. Zavorra hooks into Python's
import system in the test process and hands it the other source when a changed file is
imported. So several versions are tested at the same time in one folder, an editable
install needs nothing special, and stopping Zavorra halfway leaves nothing behind. With other
languages all of this happens in the copies. Only `--apply` writes, at the end.
