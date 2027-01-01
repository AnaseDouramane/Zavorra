---
name: zavorra
description: Find the lines of a change that no test needs, then delete each or write its test. Use after writing or changing code that has tests (Python, JavaScript, TypeScript, Java, C#, Go, Rust, PHP, Ruby), before saying it is done, or when asked to simplify a change.
allowed-tools: Bash(zavorra --json --minutes 10)
---

Run it from the project, on the uncommitted changes or, when there are none, on the branch:

```bash
zavorra --json --minutes 10
```

If the command is missing, use
`uvx --from git+https://github.com/AnaseDouramane/Zavorra zavorra`, in a Python project with
`--python` and the project's interpreter. If it does not find the tests, say how to run them: `--test 'make check'`.

For each entry in `findings`, read the code around it and choose one:

- **It was asked for, or it protects something real**, such as an input check at the edge of
  the program: keep it, and write the test that fails without it.
- **It was not**: delete it. `effect` helps to tell. With `unused`, nothing that stays has its
  name. With `nothing`, the tests run it and nothing changes. With `work`, it only saves time:
  keep it if speed was asked for. With `unchecked`, it does something that no test looks at,
  and `detail` says what. With `never runs`, no test gets there. When `alone` is false, it can
  go only together with other lines of the list.

`example`, when there is one, is a call in which the line matters: what happens `with` it and
`without` it. If that call can really happen, it is the test to write, with what the code should
do. If it cannot, the line can go.

Do not write a test only to keep a line that nobody asked for. `zavorra --apply` takes out
everything on the list: use it only when all of it should go. `zavorra --undo` puts it back.

Run the tests at the end, and tell the user what was deleted and what is now tested.
