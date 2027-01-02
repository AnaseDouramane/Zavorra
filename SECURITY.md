# Security

## Report a problem

Please do not open a public issue for it. Use
[Report a vulnerability](https://github.com/AnaseDouramane/Zavorra/security/advisories/new), which
only the maintainer sees. Say what you ran, on what, and what happened.

## What Zavorra does with a project

**It runs the project's tests, many times.** So it can do all that they can: read your files, use
your network and your credentials. Run it only on code whose tests you would run, and for a pull
request from a stranger do as you do for its tests. In GitHub Actions that means `pull_request`,
which has no secrets, never `pull_request_target` with a checkout of their branch.

**The tests run without parts of the change.** A line that keeps a test from doing harm can be one
of them. If your tests can reach something real, use a container.

Beyond that:

- It sends nothing anywhere. It opens no connection and has no telemetry; the tests and the build
  tools that it starts can.
- Only `--apply` and `--undo` write to your files, and only to those of the repository. A link to a
  file outside is not followed. What `--apply` replaced is in `.git/zavorra` until `--undo`.
- With languages other than Python the tests run in copies, in a temporary folder that only you can
  read. They hold all that the project does, such as an `.env`, and are deleted at the end. After a
  `kill -9` they stay: look for `zavorra-*` and `zv*` there.
- `node_modules` and `vendor` are linked in the copies. A file there that your tests write to is
  written in yours too by the first two runs, as when you run them yourself, and by no other.
- It calls your functions with arguments that no test has. Python code cannot write files, start
  programs or open connections in these calls, nor use those that the test has open. Libraries in C
  could do it without Python knowing. On Linux the kernel refuses them files from version 5.13 on,
  and TCP connections from 6.7 on. On macOS nothing does. `--no-examples` turns these calls off.
- Text from the code is shown with its control characters written out, so that a line in a change
  cannot change what your terminal shows.
- The skill for Claude Code allows one command without asking, `zavorra --json --minutes 10`. Any
  other asks, since `--test` and `--python` run what they are given.

These are checked by [`tests/test_security.py`](tests/test_security.py).
