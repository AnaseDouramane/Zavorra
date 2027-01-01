# Zavorra

**Find the lines you added that no test needs.**

[![CI](https://github.com/AnaseDouramane/Zavorra/actions/workflows/ci.yml/badge.svg)](https://github.com/AnaseDouramane/Zavorra/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/AnaseDouramane/Zavorra)](https://github.com/AnaseDouramane/Zavorra/blob/main/LICENSE)

Coding agents write too much: a check for something that cannot happen, a `try` around
code that does not raise, a helper nobody calls. It all looks reasonable, and you are the
one who has to read it.

Zavorra (Italian for *ballast*) takes each piece of your change out, runs the tests, and
tells you what nobody missed. No model, no score, no opinion: only your own tests.

It works with **Python, JavaScript, TypeScript, Java, C#, Go, Rust, PHP and Ruby**, and with C
and C++ when you say how to run the tests.

![A change of 23 lines of code, 17 of them struck through](https://raw.githubusercontent.com/AnaseDouramane/Zavorra/main/docs/images/demo.png)

```bash
pip install git+https://github.com/AnaseDouramane/Zavorra
zavorra
```

```text
$ zavorra
shop/cart.py
      8  MAX_DISCOUNT = 100                                only lines that can go use it
  11-12  class DiscountError(ValueError):                  only lines that can go use it
  17-21  try:                                              no test makes it catch anything
           changes only the error with value = '': raises DiscountError, without it raises InvalidOperation
  26-27  if items is None:                                 no test runs it
           matters with items = None: returns Decimal('0'), without it raises TypeError
  28-29  if not isinstance(items, list):                   no test runs it, nor in 71 other calls
  30-33  try:                                              no test makes it catch anything
           changes only the error with items = [{}]: raises DiscountError, without it raises KeyError
     34  if discount:                                      tests run it, and it changes nothing
           matters with discount = None: returns Decimal('19.98'), without it raises TypeError
  36-37  if discount > MAX_DISCOUNT:                       no test runs it
           matters with discount = 101: returns Decimal('0.00'), without it returns Decimal('-0.1998')
  42-44  def format_total(items, discount=0, currency="E…  nothing in the project uses it

17 of 23 added lines (74%) can go and all 2 tests still pass.
   4 used by nothing that stays
   1 run in tests, with no effect
  12 not run in any test
Each is code you do not need, or a test you do not have.
```

And on code that many people use: [validator.js](https://github.com/validatorjs/validator.js) can
tell whether a US bank routing number is valid. On
[the commit that added it](https://github.com/validatorjs/validator.js/commit/19f11cf77685652d15ed516b1ecdaf477a5ee89b),
Zavorra takes out the whole checksum:

```diff
   if (!isRoutingReg.test(str)) return false;

   let checkSumVal = 0;
-  for (let i = 0; i < str.length; i++) {
-    if (i % 3 === 0) checkSumVal += str[i] * 3;
-    else if (i % 3 === 1) checkSumVal += str[i] * 7;
-    else checkSumVal += str[i] * 1;
-  }
   return (checkSumVal % 10 === 0);
```

Every test passes without it, in version 13.15.35 too, and a number with a wrong last digit becomes
valid. That code is right and has to stay. What was missing is a test, and coverage says 100%.

It judges your uncommitted changes, or else your branch. Your files are not touched unless
you ask. Zavorra itself needs git and Python 3.12 or later, whatever your project is written in.

```bash
zavorra --base main       # everything since main
zavorra --apply           # take the lines out, and check with the tests
zavorra --undo            # put them back
zavorra --diff            # the same, as a patch
zavorra --minutes 5       # stop after five minutes, with what was found until then
zavorra -- tests/unit     # arguments after -- go to your test tool
```

## Languages

There is nothing to set up: Zavorra looks for the test tool that the project already uses.

| | Tests | Must go well, too |
| --- | --- | --- |
| Python | pytest | |
| JavaScript, TypeScript | Vitest, Jest, Mocha, `node --test`, `bun test` | `tsc` |
| Java | Maven, Gradle | the build |
| C# | `dotnet test` | the build |
| Go | `go test` | `go vet` |
| Rust | `cargo test` | `cargo check` |
| PHP | PHPUnit, Pest | PHPStan, if you use it |
| Ruby | RSpec, Minitest | |
| C, C++, or another tool | `zavorra --test 'make check'` | |

Every language has the same search and the same guarantee: what you see has passed all your
tests, with the lines gone. Only for Python, Zavorra also says what each line did, as below.
When a change has more than one language, each is judged with its own tests.

## It helps you decide

"No test needs it" has more than one reason, and you would not treat them alike. In every
language Zavorra tells apart what no test runs, what runs without mattering, and what nothing
uses. In Python it also looks at:

- **What it did in the tests.** They run with it and without it, and all that the function did
  is compared: what it returned or raised, how it left its arguments, what it printed, logged
  or wrote.

  ```text
     8  items = list(items)              tests run it, and it changes nothing
  11-12  if discount < 0:                no test checks: returns 6, not 5
  18-19  if n in CACHE:                  same results without it, with more work
     33  self.count += 1                 no test checks: leaves another self.count
  ```

- **A call in which it would matter.** The function is called with other arguments, taken from
  the code around it: a constant, `None`, an empty list. `matters with discount = 101` is the
  test you forgot, or a case that never comes. You know which.

How far to trust it? In the 96 commits below, half of the tests were hidden from Zavorra. Then
the hidden half told how often it needed what Zavorra had found:

| Zavorra said | A hidden test needed it |
| --- | --- |
| tests run it, and none fails without it | 19% |
| no test runs it | 66% |
| here is a call in which it matters | 63% |
| tried 20 other calls or more, and it never mattered | 35% |

So a line that your tests run without needing it is most often one to delete. A line that no
test runs is more often a test to write.

## On real commits

96 commits from 14 open source projects (packaging, sqlglot, isort, marshmallow, pluggy and
others), each judged against its parent. Eight of the projects were added at the end, to see
how it does on code it was not written for:

- **0 of 96** had a test fail once the lines were gone, with the project's own pytest and
  without Zavorra.
- **533 of 2982** added lines (18%) could go. In 37 commits, nothing could.
- Most of those lines do run in the tests: coverage counts them as fine.

| Commits | Number | Lines that can go | 95% interval |
| --- | --- | --- | --- |
| Signed by a coding agent | 38 | 22% | 13% to 33% |
| Not signed | 58 | 16% | 11% to 20% |

This does not show that agents are worse: the intervals overlap, and without performance
work, which no test is meant to notice, it is 18% and 15%. With one process each, half of the
commits took less than 31 seconds; the slowest took 10 minutes.
[Method](https://github.com/AnaseDouramane/Zavorra/blob/main/bench/README.md) ·
[Every commit](https://github.com/AnaseDouramane/Zavorra/blob/main/bench/results/REPORT.md)

And 71 commits from 24 projects in the other languages, such as gin, express, hono, serde_json,
gson, Markdig, Monolog and Rack. **0 of 71** had a test or the build fail once the lines were gone:

| | Commits | Lines that can go | Half take less than |
| --- | --- | --- | --- |
| Go | 8 | 49 of 280 (18%) | 90 seconds |
| JavaScript | 6 | 30 of 124 (24%) | 56 seconds |
| TypeScript | 12 | 195 of 643 (30%) | 78 seconds |
| Rust | 9 | 37 of 292 (13%) | 93 seconds |
| Java | 9 | 29 of 254 (11%) | 7 minutes |
| C# | 9 | 23 of 345 (7%) | 6 minutes |
| PHP | 9 | 10 of 162 (6%) | 9 seconds |
| Ruby | 9 | 16 of 168 (10%) | 39 seconds |

Three quarters of the lines in TypeScript are one commit of
[marked](https://github.com/markedjs/marked/commit/1ce59ea827272b5d067f1e06d3ee4a1d52b1d9bb): what
keeps old renderers working came in without a test that runs it. In five commits the limit of 12
minutes ended the search before it was done. They ran two at a time on 4 cores.

Zavorra was tried out and fixed on those 24 projects, so they say little about one it has never
seen. For that there are 8 more, one for each language, chosen at the end: urfave/cli, validator.js,
zod, chrono, Commons CLI, Serilog, phpdoc-parser and Liquid. On the first run, **1 of 21** commits
had tests fail with the lines gone: in zod, where the package's own test script does not start and
Zavorra judged by the tests of another one. That is fixed, and now it is 0 of 24, with 14% of the
lines that can go. So on a new project, look at how many tests Zavorra says that pass: it should be
all of yours.
[Every commit](https://github.com/AnaseDouramane/Zavorra/blob/main/bench/results/LANGUAGES.md)

## With a coding agent

Agents are good at removing code once something tells them which. In `AGENTS.md`:

```text
Before you finish, run `zavorra`. For each line it lists, delete it, or write the test
that fails without it if the behaviour was asked for.
```

`zavorra --json` gives the same list as data.

In Claude Code, the same as a skill that it uses by itself:

```text
/plugin marketplace add AnaseDouramane/Zavorra
/plugin install zavorra@zavorra
```

## In CI

```yaml
- run: zavorra --base origin/main --fail-over 40
```

This fails when more than 40% of the added lines can go. Check out with `fetch-depth: 0`. On
GitHub Actions, each finding is also a note on its line of the pull request.

## What it does not tell you

**A line no test needs can still be right.** An input check, an error message, a cache or a
fast path: if no test notices, Zavorra lists it. That is why it says "code you do not need,
*or a test you do not have*", and why `--apply` is not the default.

**Your tests run without parts of your code.** If a missing check could make a test delete
or send something real, use a container. The calls with other arguments cannot write files,
start programs or open connections; `--no-examples` turns them off. All that Zavorra can and
cannot do to a project is in [SECURITY.md](https://github.com/AnaseDouramane/Zavorra/blob/main/SECURITY.md).

It runs your whole suite at least twice and parts of it many times, so it is for a change that is
ready, not for every save. Files that no test imports are named, not judged.
[Every known limit](https://github.com/AnaseDouramane/Zavorra/blob/main/docs/limitations.md) ·
[How it works](https://github.com/AnaseDouramane/Zavorra/blob/main/docs/how-it-works.md)

## How is this different from…

- **Coverage** says which lines run. Most of what Zavorra finds did run: nothing checked
  what it did.
- **Mutation testing** (mutmut, Stryker, PIT) changes each line to grade your tests, on its own.
  Zavorra takes out as much as it can at once, to shrink your change.
- **Dead code finders** (vulture, knip) see names nobody refers to, in the whole project and in a
  second. They do not see a check that never matters.
- **[slopcut](https://pypi.org/project/slopcut/)** has the same aim. It takes back whole edits
  of an agent's session. Zavorra goes down to a single statement, and needs no session.
- **Asking an agent to simplify** gives you another opinion to review.

If it is wrong about one of your lines,
[please say so](https://github.com/AnaseDouramane/Zavorra/issues). See also
[Impacta](https://github.com/AnaseDouramane/Impacta), which runs only the tests your change
affects.

MIT license.
