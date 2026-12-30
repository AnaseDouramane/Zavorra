# Contributing to Zavorra

Bug reports, ideas and pull requests are welcome. The most useful report is a line that
Zavorra was wrong about: the change, the line, and what it said.

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```bash
git clone https://github.com/AnaseDouramane/Zavorra.git
cd Zavorra
uv sync
```

Run the same checks as CI before opening a pull request:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -n auto
```

Commits follow [Conventional Commits](https://www.conventionalcommits.org/).
