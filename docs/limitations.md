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
- It runs the whole suite at least twice, three times with `--apply`, and parts of it many
  times: about once for each new line that has to stay, when each has its own test. A change of
  hundreds of lines with a slow suite can take an hour, and a whole library given as one
  change (1200 lines, a suite of one second) takes more than 25 minutes. Choose the tests that matter:
  `zavorra -- tests/unit`.
- A run you stop gives no result, not even the lines found so far. Your files stay as they
  were.
- A test that fails now and then can make Zavorra keep a line it could have dropped.
- Tests run at the same time in one folder. Tests that share a file or a port can disturb
  each other; that makes Zavorra keep a line it could have dropped, never the reverse. Use
  `-j1` if it happens.
- A result is a smallest one only for the order tried: there can be another set of lines
  to remove.
- The new tests of a change count like the others. An agent that wrote a needless function
  and a test for it has a function some test needs.
- Code that reads its own source file (`inspect.getsource`) sees the file on disk.
- Some code runs as it is on the disk, whatever Zavorra takes out: a script your tests start
  by its path (`python script.py`), a program they start with `python -I` or without your
  environment variables, and code compiled by something other than Python's own import
  system. A line that only those need can be listed by mistake. `--apply` runs the tests on
  the real files, and puts them back if one fails.
- A name that is taken out stays in `__all__`, and in files of yours that no test imports.
- An import that only a removed line used can stay behind: `ruff check --fix` takes it out.
