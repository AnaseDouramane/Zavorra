# Limits

**"No test needs it" is not "nobody needs it".** Input checks, error messages and rare
cases are often right and untested, and a fast path or a cache changes only how long
things take. Zavorra cannot tell those from dead weight. It gives
you the list; for each entry, delete the line or write the test.

**Your tests run without parts of your code.** A check such as `if not dry_run:` can be
what keeps a test from deleting a file or calling a service. If your tests can reach
anything real, run Zavorra in a container.

- Only added code is judged. A line you changed is not, nor an argument added to a call
  that was already there.
- Python 3.12 or later, pytest and git only.
- It runs the whole suite at least twice, and parts of it many times. On a slow suite, choose the
  tests that matter: `zavorra -- tests/unit`.
- Tests run at the same time in one folder. Tests that share a file or a port can disturb
  each other; that makes Zavorra keep a line it could have dropped, never the reverse. Use
  `-j1` if it happens.
- A result is a smallest one only for the order tried: there can be another set of lines
  to remove.
- The new tests of a change count like the others. An agent that wrote a needless function
  and a test for it has a function some test needs.
- Code that reads its own source file (`inspect.getsource`) sees the file on disk.
- A program your tests start with `python -I` or `-E`, and code compiled by something other
  than Python's own import system, runs as it is on disk.
- An import that only a removed line used can stay behind: `ruff check --fix` takes it out.
