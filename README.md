# Zavorra

**Find the lines you added that no test needs.**

[![CI](https://github.com/AnaseDouramane/Zavorra/actions/workflows/ci.yml/badge.svg)](https://github.com/AnaseDouramane/Zavorra/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/AnaseDouramane/Zavorra)](https://github.com/AnaseDouramane/Zavorra/blob/main/LICENSE)

Coding agents write too much: a check for something that cannot happen, a `try` around
code that does not raise, a helper nobody calls. It all looks reasonable, and you are the
one who has to read it.

Zavorra (Italian for *ballast*) takes each piece of your change out, runs the tests, and
tells you what nobody missed. No model, no score, no opinion: only your own tests.

![A change of 23 lines of code, 17 of them struck through](https://raw.githubusercontent.com/AnaseDouramane/Zavorra/main/docs/images/demo.png)

```bash
pip install git+https://github.com/AnaseDouramane/Zavorra
zavorra
```

```text
$ zavorra
shop/cart.py
      8  MAX_DISCOUNT = 100                                no test fails without it
  11-12  class DiscountError(ValueError):                  no test fails without it
  17-21  try:                                              no test makes it catch anything
  26-27  if items is None:                                 no test runs it
  28-29  if not isinstance(items, list):                   no test runs it
  30-33  try:                                              no test makes it catch anything
     34  if discount:                                      tests pass without the condition
  36-37  if discount > MAX_DISCOUNT:                       no test runs it
  42-44  def format_total(items, discount=0, currency="E…  no test runs it

17 of 23 added lines (74%) can go and all 2 tests still pass.
Each is code you do not need, or a test you do not have.
```

It judges your uncommitted changes, or else your branch. Your files are not touched unless
you ask. Python 3.12 or later, with pytest and git.

```bash
zavorra --base main       # everything since main
zavorra --apply           # take the lines out, and check with the tests
zavorra --diff            # the same, as a patch
zavorra -- tests/unit     # arguments after -- go to pytest
```

## On real commits

91 commits from 14 open source projects (packaging, sqlglot, isort, marshmallow, pluggy and
others), each judged against its parent. Eight of the projects were added at the end, to see
how it does on code it was not written for:

- **0 of 91** had a test fail once the lines were gone, with the project's own pytest and
  without Zavorra.
- **517 of 2811** added lines (18%) could go. In 35 commits, nothing could.
- Most of those lines do run in the tests: coverage counts them as fine.

| Commits | Number | Lines that can go | 95% interval |
| --- | --- | --- | --- |
| Signed by a coding agent | 38 | 22% | 13% to 33% |
| Not signed | 53 | 16% | 12% to 21% |

This does not show that agents are worse: the intervals overlap, and without performance
work, which no test is meant to notice, it is 18% and 16%. Half of the commits took less than
50 seconds; the slowest, with 286 lines to judge, took 24 minutes.
[Method](https://github.com/AnaseDouramane/Zavorra/blob/main/bench/README.md) ·
[Every commit](https://github.com/AnaseDouramane/Zavorra/blob/main/bench/results/REPORT.md)

## With a coding agent

Agents are good at removing code once something tells them which. In `AGENTS.md`:

```text
Before you finish, run `zavorra`. For each line it lists, delete it, or write the test
that fails without it if the behaviour was asked for.
```

`zavorra --json` gives the same list as data.

## In CI

```yaml
- run: zavorra --base origin/main --fail-over 40
```

This fails when more than 40% of the added lines can go. Check out with `fetch-depth: 0`.

## What it does not tell you

**A line no test needs can still be right.** An input check, an error message, a cache or a
fast path: if no test notices, Zavorra lists it. That is why it says "code you do not need,
*or a test you do not have*", and why `--apply` is not the default.

**Your tests run without parts of your code.** If a missing check could make a test delete
or send something real, use a container.

It runs your whole suite at least twice and parts of it many times, so it is for a change that is
ready, not for every save. Files that no test imports are named, not judged.
[Every known limit](https://github.com/AnaseDouramane/Zavorra/blob/main/docs/limitations.md) ·
[How it works](https://github.com/AnaseDouramane/Zavorra/blob/main/docs/how-it-works.md)

## How is this different from…

- **Coverage** says which lines run. Most of what Zavorra finds did run: nothing checked
  what it did.
- **Mutation testing** changes each line to grade your tests. Zavorra takes out as much as
  it can at once, to shrink your change.
- **Linters and dead code finders** see code nobody refers to, not a check that never matters.
- **Asking an agent to simplify** gives you another opinion to review.

If it is wrong about one of your lines,
[please say so](https://github.com/AnaseDouramane/Zavorra/issues). See also
[Impacta](https://github.com/AnaseDouramane/Impacta), which runs only the tests your change
affects.

MIT license.
