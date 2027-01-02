# Benchmark

Three questions. How much of what people and agents add can go without a test noticing? Do the
project's tests still pass when it is gone? And is a line that no test needs really needless?

```bash
uv run python bench/run.py       # the first two; it continues where it stopped
uv run python bench/hidden.py    # the third, on the same commits
uv run python bench/report.py    # writes results/REPORT.md
```

## Method

- **Projects** are in [`projects.toml`](projects.toml), with the rule they were chosen by.
- **Commits** since June 2025 that change both source and tests and add 10 to 400 lines
  that Zavorra can judge. From each project, a random sample with a fixed seed of up to 6
  whose message says a coding agent took part (`Co-Authored-By: Claude`, for example), and
  up to 6 whose message does not. The projects marked `new` have up to 4 of each, and sqlglot
  3, because its suite is slow.
- **Each commit** gets its own environment, with the package versions of its day, and is
  judged against its parent.
- **The check**: the lines are taken out for good with `--apply`, and the project's own
  pytest runs without Zavorra. Every test that passed before must pass. A test that fails
  gets a second run, for those that fail now and then. Tests whose name changes at each run
  (one with the time in it, for example) are not counted.

## With half of the tests hidden

No tool can tell whether a line is needless when no test speaks of it. But one can hide tests:

- For each of the same commits, half of the tests are taken away, chosen by a digest of the name
  of the function, so that all the cases of a test go together. Zavorra looks for lines that
  the other half does not need.
- Then each finding is taken out, by itself or with those it depends on, and the hidden tests
  run. When one fails that passes otherwise, the line was needed, and only the test was missing.
- "Needed" counts only findings in a function that a hidden test runs: about the others the
  hidden tests have nothing to say.

A project with half of its tests is tested worse than most, so the share of needed lines says
how a finding should be read, not how often Zavorra is wrong. What to look at is the difference
between the rows: whether a call in which a line matters tells needed lines from needless ones.
Twelve of these commits were looked at while the search for such calls was written. Without
them, the four shares in the README are 17%, 64%, 56% and 36%, instead of 19%, 65%, 62% and 36%.

What came out: that a test runs the line is the best sign that it can go (19% needed, with a 95%
interval from 13% to 27%, against 65%, from 54% to 75%, when no test runs it). A call in which
it matters is a sign that it should stay (62%, from 44% to 80%, against 36%, from 24% to 47%,
when 20 calls or more showed nothing), also among the lines that no test runs: 83% against 56%.
Among those that tests do run there are too few such calls to tell.

## Other languages

```bash
uv run python bench/languages.py            # it continues where it stopped
uv run python bench/languages.py --report   # writes results/LANGUAGES.md
```

- **Projects** are in [`languages.toml`](languages.toml): three well known ones for each language
  (two for JavaScript, four for TypeScript), whose tests need no service and run on Linux.
- **Commits** since January 2024 that change both source and tests, with 10 to 400 lines that
  Zavorra can judge. From each project, the first 3 of a random order with a fixed seed that
  build here, and where no more than one test in five fails as it is. The report says how many
  were left out, and why.
- **The check** is the same as above, with the project's own command: the lines are taken out for
  good, and every test that passed before must pass, and the build too.
- The numbers are from commit `0468ed3`, with `-j2`, two commits at once on 4 cores, and a limit of
  12 minutes for each. They are times under load: one commit alone takes less. In that run Zavorra
  found nothing in Markdig `14cd25c744`, where other runs found 13 lines: a test that began to fail
  took back all the rest. That is fixed, and the numbers of Markdig are from `ce6b2ac`, with
  nothing else running.
- These projects are also where the support for each language was tried out. What went wrong on
  their commits was fixed until nothing did, so the 0 says that it holds on code of many kinds,
  not how it would do on a project that it has never seen.
- **The projects marked `new`**, one for each language, were chosen at the end, before Zavorra had
  run on any of them. This is what the first run (commit `57b54c8`, 21 commits) got wrong there:
  - zod `0a76f3d7ba`: 19 tests failed with the lines gone. The package's own test script does not
    start, and Zavorra took the one test of another package for all there was. It now runs the
    tests from the root, and judges nothing when those of a package do not run.
  - Liquid `4e5198ba69`: Zavorra stopped, since it took `spec/` for RSpec's.
  - urfave/cli `8e4a757f82` and Serilog `6e6507c4f0`: it could not tell which lines run.
  - validator.js was not in that run: our setup did not install it.

  The numbers in the report are from after those fixes, from the same commit as the others.

## How to read it

- "Not signed" does not mean written by hand. Many people do not say.
- The intervals of the two groups overlap: with this few commits, chance could explain the
  difference. This is not evidence that agents add more needless code than people do.
- Code that is there for speed is always listed, since no test is meant to notice it. The
  report has the numbers without commits that say they are about performance. That split
  was made after seeing the first results.
- Zavorra's rules for what not to judge (annotations, moved code, `assert`, `__slots__`)
  were written after reading false alarms on commits of the first six projects. The report
  has the projects marked `new` in a row of their own: they were chosen when the rules were
  there, but a few bugs were fixed after a first, partial run on them.
- The numbers are from commit `0468ed3`, those with hidden tests from `ce6b2ac`. The times are for
  one process per commit (`-j1`), four commits at once, on 4 cores. By default Zavorra uses all the
  cores, and takes less.
- What Zavorra finds can depend on chance, when a test draws random numbers or fails now and
  then: another run can list more lines, or fewer. In more-itertools `6887a7bd5a` a test divides by
  a random number that can be 0, and fails two times in five. Zavorra listed 11 lines in one run
  and 6 in another, and none that a test needs.
- Only the tests in the repository count. sqlglot keeps some of its own in another one, and
  half of commit `54e1455fd7` is listed for that reason.
- `silent` in the raw results says how many tests were skipped or failed in our
  environment. Code only those tests need is listed as well: all 11 lines of cachetools
  `a14178f0cd`, for example. The report has a row without the commits where a test failed.
