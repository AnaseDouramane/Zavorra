"""Take out as much of a change as the tests allow."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

from zavorra.changes import ChangedFile
from zavorra.errors import ZavorraError
from zavorra.pieces import FilePieces, Piece
from zavorra.runner import Baseline

Group = list[Piece]


class Tests(Protocol):
    def passes(self, sources: dict[Path, str], tests: frozenset[str]) -> bool: ...

    def failing(self, sources: dict[Path, str], tests: frozenset[str]) -> frozenset[str]: ...

    def unsteady(self, tests: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]: ...

    def stop(self) -> None: ...

    @property
    def blamed(self) -> set[str]: ...


class Search:
    """Groups of pieces are tried together; one that fails is split, down to single pieces.

    Each try runs only the tests that reach the pieces, so a try can pass by mistake. The
    result cannot: at the end every test runs, and what fails sends the search back.
    """

    def __init__(
        self,
        files: Sequence[FilePieces],
        baseline: Baseline,
        runner: Tests,
        jobs: int,
        progress: Callable[[int], None] = lambda lines: None,
    ) -> None:
        self.files: dict[ChangedFile, FilePieces] = {f.file: f for f in files}
        self.baseline = baseline
        self.runner = runner
        self.jobs = jobs
        self.progress = progress
        self.accepted: Group = []
        self.tests = baseline.passed  # those that have to pass at the end
        self.dropped: frozenset[str] = frozenset()  # those that do not even pass every time
        self._alone: frozenset[str] = frozenset()  # tests that fail when others do not run
        self._steady: frozenset[str] = frozenset()  # tests that do pass when others do not run
        self._compared = False
        self._always: frozenset[str] = frozenset()
        self._refused: Group = []
        self._known: dict[tuple[tuple[tuple[str, str], ...], frozenset[str]], bool] = {}

    def run(self) -> Group:
        with ThreadPoolExecutor(self.jobs) as pool:
            self._pool = pool
            try:
                self._search()
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                self.runner.stop()
                raise
        return self.accepted

    def _search(self) -> None:
        statements = [p for f in self.files.values() for p in f.statements]
        idle = list(self._idle(statements))
        if idle:
            self._settle([idle])
        self._settle(self._chunks(self._open(statements)))
        while self._learn():
            self._refused.clear()
            self._settle(self._chunks(self._open(statements)))
        self._again()
        self._confirm()

    def _learn(self) -> bool:
        """Whether tries failed because of tests that fail with all of the change there too.

        Some have another name each time; others need a test that runs before them.
        """
        suspects = frozenset(self.runner.blamed) & self.tests - self._alone - self._steady
        if not suspects:
            return False
        failing, missing = self.runner.unsteady(suspects)
        self._steady |= suspects - failing - missing
        self._alone |= failing
        self._drop(missing)
        return bool(failing or missing)

    def _drop(self, tests: frozenset[str]) -> None:
        self.dropped |= tests
        self.tests -= tests
        self._always -= tests
        if not self.tests:
            raise ZavorraError("no test passes every time, so none can judge the change")

    def never_ran(self, piece: Piece) -> bool:
        ran = self.baseline.ran.get(os.path.realpath(piece.file.path), set())
        return not piece.body & ran

    def _idle(self, pieces: Iterable[Piece]) -> Iterable[Piece]:
        """The largest pieces that no test runs: most can go in a single try."""
        for piece in pieces:
            if piece.kind != "if" and self.never_ran(piece):
                yield piece
            else:
                yield from self._idle(piece.children)

    def _open(self, pieces: Iterable[Piece]) -> Group:
        """Leave out what an accepted piece already covers."""
        gone = self._gone()
        return [p for p in pieces if not (p.deleted & self.files[p.file].judged) <= gone[p.file]]

    def _gone(self) -> dict[ChangedFile, set[int]]:
        gone: dict[ChangedFile, set[int]] = {file: set() for file in self.files}
        for piece in self.accepted:
            gone[piece.file] |= piece.deleted & self.files[piece.file].judged
        return gone

    def _chunks(self, pieces: Group) -> list[Group]:
        size = max(1, -(-len(pieces) // self.jobs))
        return [pieces[i : i + size] for i in range(0, len(pieces), size)]

    def _settle(self, groups: list[Group]) -> None:
        while groups:
            groups = [g for group in groups if (g := self._open(group))]
            results = list(self._pool.map(lambda g: self._try([*self.accepted, *g], g), groups))
            winners = [g for g, ok in zip(groups, results, strict=True) if ok]
            losers = [g for g, ok in zip(groups, results, strict=True) if not ok]
            together = [piece for group in winners for piece in group]
            if len(winners) > 1 and not self._try([*self.accepted, *together], together):
                for group in winners:
                    if self._try([*self.accepted, *group], group):
                        self.accepted.extend(group)
                    else:
                        losers.append(group)
            else:
                self.accepted.extend(together)
            self.progress(sum(map(len, self._gone().values())))
            groups = [part for group in losers for part in self._split(group)]

    def _split(self, group: Group) -> list[Group]:
        if len(group) > 1:
            half = len(group) // 2
            return [group[:half], group[half:]]
        piece = group[0]
        self._refused.append(piece)
        if piece.definition and self.never_ran(piece) and self._is_used(piece):
            return []  # something no test reaches calls it: an empty function would be worse
        return [piece.children] if piece.children else []

    def _is_used(self, piece: Piece) -> bool:
        parts = self.files[piece.file]
        source = parts.render([*(p for p in self.accepted if p.file is piece.file), piece])
        return source is not None and parts.leaves_undefined(source)

    def _again(self) -> None:
        """What only the pieces now gone were using can go too."""
        for _ in range(3):
            text = "\n".join("\n".join(p.file.lines[p.start - 1 : p.end]) for p in self.accepted)
            words = set(re.findall(r"\w+", text))
            retry = self._open(p for p in self._refused if p.names & words)
            before = len(self.accepted)
            self._refused = [p for p in self._refused if p not in retry]
            self._settle([[piece] for piece in retry])
            if len(self.accepted) == before:
                return

    def _confirm(self) -> None:
        """Run every test on the result; when some fail, find which pieces they need."""
        while self.accepted:
            failing = self._failing()
            if failing and not self._compared:
                self._compared = True
                failing_anyway, missing = self.runner.unsteady(self.tests)
                self._drop(failing_anyway | missing)
                failing -= self.dropped
            if failing:  # the same run again, for a test that fails now and then
                failing &= self._failing()
            if not failing:
                return
            fresh = failing - self._always - self._alone
            # Nothing new to learn from: trust no selection.
            self._always = self._always | fresh if fresh else self.tests
            candidates, self.accepted = self.accepted, []
            if not fresh:
                self._known.clear()
                candidates = candidates[: len(candidates) // 2]
            self._settle([candidates])

    def _failing(self) -> frozenset[str]:
        sources = self._sources(self.accepted)
        return self.tests if sources is None else self.runner.failing(sources, self.tests)

    def _sources(self, pieces: Group) -> dict[Path, str] | None:
        sources = {}
        for file, parts in self.files.items():
            mine = [p for p in pieces if p.file is file]
            if mine:
                source = parts.render(mine)
                if source is None or parts.leaves_undefined(source):
                    return None
                sources[file.path] = source
        return sources

    def _try(self, pieces: Group, new: Group) -> bool:
        sources = self._sources(pieces)
        if sources is None:
            return False
        tests = self._tests_for(new)
        if not tests:
            return True  # nothing reaches it; the run at the end has the last word
        key = (tuple(sorted((str(p), s) for p, s in sources.items())), tests)
        if key not in self._known:
            self._known[key] = self.runner.passes(sources, tests)
        return self._known[key]

    def _tests_for(self, pieces: Group) -> frozenset[str]:
        tests: set[str] = set(self._always)
        for piece in pieces:
            path = os.path.realpath(piece.file.path)
            if path not in self.baseline.loaded:
                continue
            first, last = piece.scope or (piece.start, piece.end)
            found: set[str] = set()
            for line in range(first, last + 1):
                found |= self.baseline.tests.get((path, line), set())
            if piece.scope is None:
                everyone = {
                    test
                    for (file, _), reached in self.baseline.tests.items()
                    if file == path
                    for test in reached
                }
                if not piece.definition:
                    found = everyone or set(self.baseline.passed)
                elif not found:
                    # Enough to see that the module can still be imported.
                    found = {min(everyone or self.baseline.passed)}
            tests |= found
        if self._always >= self.tests:
            return self.tests
        return frozenset(tests) & self.tests - self._alone
