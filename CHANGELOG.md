# Changelog

All notable changes to Zavorra are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0, a minor
version can change behaviour or options.

## [Unreleased]

## [0.1.0] - 2026-12-30

First version.

- `zavorra` lists the pieces of a change that every test passes without, down to a single
  statement, and checks the result in a normal run of your tests.
- It works with Python, JavaScript, TypeScript, Java, C#, Go, Rust, PHP and Ruby, with the test
  tool that the project uses, and with any other through `--test COMMAND`.
- For each one it says whether tests run it and whether anything uses it. In Python it also says
  what it did in the tests, and shows a call in which it would matter.
- `--apply` takes the lines out and `--undo` puts them back.
- `--diff` and `--json` are for other programs, and `--fail-over` is for CI. On GitHub Actions
  the findings are notes on the pull request.
- `--minutes` or Ctrl-C stop the search, with what was found until then.
- A plugin for Claude Code.
- [SECURITY.md](SECURITY.md) says what Zavorra can and cannot do to a project.

[Unreleased]: https://github.com/AnaseDouramane/Zavorra/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/AnaseDouramane/Zavorra/releases/tag/v0.1.0
