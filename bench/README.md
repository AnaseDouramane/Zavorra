# Benchmark

Two questions: how much of what people and agents add can go without a test noticing, and
do the project's tests still pass when it is gone?

```bash
uv run python bench/run.py       # measures, and continues where it stopped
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
- The numbers are from commit `1a63356`, and `256b457` for the last four. Later fixes change messages and output, not which
  lines are listed.
- Only the tests in the repository count. sqlglot keeps some of its own in another one, and
  half of commit `54e1455fd7` is listed for that reason.
- `silent` in the raw results says how many tests were skipped or failed in our
  environment. Code only those tests need is listed as well: all 11 lines of cachetools
  `a14178f0cd`, for example. The report has a row without the commits where a test failed.
