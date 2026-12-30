# How it works

1. **What was added.** git says which lines are new. Those that are an old line edited or
   indented differently do not count: a refactoring should pass the same tests. Test files
   are never judged: they are the judges.

2. **What is worth judging.** Lines that no test could care about are left out: comments,
   docstrings, type annotations, `@overload`, `TYPE_CHECKING` blocks, `assert`, logging calls, code
   that was only moved or laid out differently. Zavorra compares syntax trees to tell, so
   a reformatted function counts for nothing.

3. **Pieces.** The rest is split along the syntax tree into things a person could delete:
   a function, a statement, an `except`, an `else`, the `try:` around some code.

4. **One run with everything.** All tests run once on the change as it is. Zavorra notes
   which test runs which of the changed lines. Tests that fail here have no say later.

5. **Taking pieces out.** Groups of pieces are taken out and the tests that reach them
   run. A group that breaks a test is split in two, and again, down to single pieces; a
   piece that cannot go is replaced by the pieces inside it. Taking a line out can make a
   loop endless, so each run has a limit on time and, on Linux, on memory. This is
   [delta debugging](https://www.debuggingbook.org/html/DeltaDebugger.html), on syntax
   instead of text.

6. **One last run.** Every test runs on what is left. If one fails, the pieces it needs
   go back and the search continues with that test included. The result you see has always
   passed all of them.

## Your files are not touched

A version of the code without some lines never exists on disk. Zavorra hooks into Python's
import system in the test process and hands it the other source when a changed file is
imported. So several versions are tested at the same time in one folder, an editable
install needs nothing special, and stopping Zavorra halfway leaves nothing behind. Only
`--apply` writes, at the end.
