# Limits

**"No test needs it" is not "nobody needs it".** Input checks, error messages and rare
cases are often right and untested. Zavorra says what it can about each line: that nothing
uses it, that it changes nothing in the tests, that it only saves work, or what it does that no
test looks at. But that is what happens *in your tests*. No tool can tell from them
what your users do. For each entry, delete the line or write the test. With half of a project's
tests hidden, the other half needed 65% of what no test had run, and 19% of what tests had run
without needing it: see [the benchmark](../bench/README.md#with-half-of-the-tests-hidden).

**Your tests run without parts of your code.** A check such as `if not dry_run:` can be
what keeps a test from deleting a file or calling a service. If your tests can reach
anything real, run Zavorra in a container.

- Only added code is judged. A line you changed is not, nor an argument added to a call
  that was already there.
- It runs the whole suite at least twice, three times with `--apply`, and parts of it many
  times: about once for each new line that has to stay, when each has its own test. With a slow
  suite, choose the tests that matter: `zavorra -- tests/unit`, or give it a limit:
  `--minutes 10`.
- A change that is one very long file works too: 60,000 new lines of Python took 20 seconds, and
  20,000 of JavaScript 12, with one quick test. What is nested thousands of levels deep is named,
  not judged.
- Large changes work, in more time. With a whole library as the change, on 4 cores: 1,198 lines
  took 2 minutes and 2,674 lines took 6. Of the 68,552 lines of sqlglot, with `--minutes 8`, it
  found 369 that can go, all of them code that no test runs: it had no time for more.
- To tell what a line does, at most 500 of the tests that run it are compared.
- When you stop it, with Ctrl-C or `--minutes`, you get what was found so far. It has passed
  all the tests like any other result, but there can be more.
- A test that fails now and then can make Zavorra keep a line it could have dropped. One that fails
  on the untouched change too is left out, and named. To drop a line that it needs, it would have
  to pass by chance in each of the last runs: up to ten.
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
  the real files, and puts them back if one fails. Zavorra names the tests that do this, as far
  as it can see.
- What each line does is compared by value. For an object that Zavorra cannot look into, or when
  two runs of the same code differ, it says only that no test fails.
- A call in which a line matters is one that Zavorra made up. It can be one that never happens,
  and when it finds none there can still be one: how many calls it tries depends on the time, so
  another run can find one that this run did not. It looks only where a test calls the function,
  on Linux and macOS, and not in functions that write files, start programs or use the network,
  since those calls are stopped. On macOS a library in C could still write a file by itself: see
  [SECURITY.md](../SECURITY.md). `--no-examples` turns this off.
- "Nothing in the project uses it" goes by the name, in Python files. A framework that finds
  your functions by itself, or somebody who imports your package, is not seen.
- Forks need Linux or macOS. On Windows every try is a new process, which is slower.
- A name that is taken out stays in `__all__`, and in files of yours that no test imports.
- An import that only a removed line used can stay behind: `ruff check --fix` takes it out.

## Languages other than Python

The search, the last run of every test and `--apply` are the same. What is different:

- **Zavorra does not say what a line did**, by value, nor a call in which it would matter. It
  says that no test runs it, that tests run it and pass without it, or that nothing uses it.
- **Each try starts the test tool again**, in a copy of the project. That is quick with Go, Rust,
  Ruby, PHP and JavaScript, where a try takes about a second, and slow with Maven, Gradle and
  `dotnet test`, where it takes from 3 to 15. Rust compiles every example in the docs, so with
  hundreds of them a try can take half a minute or more. Use `--minutes` there.
- **The copies need space**: one for each job and one more, in the temporary folder.
  `node_modules` and `vendor` are not copied but linked, save for what the tests write to, and `target` is copied with Rust.
  Java does not ask where temporary files go: what its tests leave there, stays there.
  A test that needs a file that git ignores finds it there; one that needs the real path of the
  project, or a port that only one can use, can fail. Then Zavorra keeps lines that could go.
- **How well it knows which tests reach a line** is not the same: by test in Go, Rust and Ruby,
  by test class in Java, C# and PHP, by test file in JavaScript and TypeScript. This changes how
  long it takes, not what it finds.
- **With `--test COMMAND`** it knows only whether the command fails. It runs for every try, and
  nothing tells whether tests run a line.
- **Names.** In Python, JavaScript, PHP and Ruby a missing function is an error only when the
  line that calls it runs. So a new function, class or method stays as long as something else
  in the project says its name, tests aside, also when that is another thing with the same name.
  A name put together at run time (`send("find_#{name}")`, `$this->$name()`) is not seen.
- **Other systems.** Code for another system or with a feature that is off (`#if`, `#[cfg]`,
  `//go:build`) is not judged.
- **JavaScript that is built first.** When the tests load `dist/`, the lines in `src/` change
  nothing. Zavorra notices that no test runs them, and starts again with `npm run build` before
  every try, which takes longer. Without such a script it can only name the files.
- **Generated files**, and minified ones, are not judged, in Python either. Zavorra knows them by
  what they say at the top, or by `linguist-generated` in `.gitattributes`, and names them.
