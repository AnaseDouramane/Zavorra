"""Take out as much of a change as the tests allow."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

from zavorra.changes import ChangedFile
from zavorra.errors import ZavorraError
from zavorra.pieces import WORD, Piece, Pieces
from zavorra.runner import SEED, Baseline

Group = list[Piece]
OTHER_SEED = "1"
MAX_SHAKE = 10.0  # seconds
CHANCES = 8  # that a test gets to fail, when it does so now and then
MANY_USES = 8  # of a variable that goes with them
RARE = 8  # lines with a word, few enough to think that they go together


_RETURN = re.compile(r"\s*return\b")  # where a compiler wants one


class Tests(Protocol):
    runs: int
    blind: list[str]  # tests that can look at the files on disk
    also: set[str]  # names in the place of tests that are something else

    def prepare(self, base: dict[Path, str], tries: int) -> None: ...

    def passes(self, sources: dict[Path, str], tests: frozenset[str], inside: bool) -> bool: ...

    def still_failing(self, sources: dict[Path, str], tests: frozenset[str]) -> frozenset[str]: ...

    def failing(
        self, sources: dict[Path, str], tests: frozenset[str], stop: bool = False, *,
        seed: str = SEED, whole: bool = False,
    ) -> frozenset[str]: ...  # fmt: skip

    def unsteady(
        self, tests: frozenset[str], seed: str = SEED
    ) -> tuple[frozenset[str], frozenset[str]]: ...

    def lost(self) -> frozenset[str]: ...

    def is_fast(self, sources: dict[Path, str]) -> bool: ...

    def seen_failing(self, sources: dict[Path, str], tests: frozenset[str]) -> frozenset[str]: ...

    def blamed(self) -> frozenset[str]: ...

    def reasons(self) -> frozenset[str]: ...

    def interrupt(self) -> None: ...

    def stop(self) -> None: ...


class Search:
    """Groups of pieces are tried together; one that fails is split, down to single pieces.

    Each try runs only the tests that reach the pieces, so a try can pass by mistake. The
    result cannot: at the end every test runs, and what fails sends the search back.
    """

    def __init__(
        self,
        files: Sequence[Pieces],
        baseline: Baseline,
        runner: Tests,
        jobs: int,
        progress: Callable[[int], None] = lambda lines: None,
        is_broken: Callable[[dict[Path, str]], bool] = lambda sources: False,
    ) -> None:
        self.files: dict[ChangedFile, Pieces] = {f.file: f for f in files}
        self._is_broken = is_broken  # though each file looks right on its own
        self.baseline = baseline
        self.runner = runner
        self.jobs = jobs
        self.progress = progress
        self.accepted: Group = []
        self.tests = baseline.passed  # those that have to pass at the end
        self.dropped: frozenset[str] = frozenset()  # those that do not even pass every time
        self.enough = False  # set at any time: look no further, and check what was found
        self.complete = True
        self._checking = False
        self._alone: frozenset[str] = frozenset()  # tests that fail when others do not run
        self._compared = False
        self._taken_back: frozenset[str] = frozenset()  # tests whose pieces were
        self._always: frozenset[str] = frozenset()
        self._importers: dict[str, set[str]] = defaultdict(set)  # file -> tests that run a line
        for (path, _), reached in baseline.tests.items():
            self._importers[path] |= reached
        self._refused: Group = []
        self._why: dict[int, frozenset[str]] = {}  # a refused piece -> what failed without it
        self._rendered: dict[tuple[ChangedFile, bool, frozenset[int]], str] = {}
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
        self._again()
        self._bound()
        self._confirm()
        if self._look_again():
            self._confirm()

    def _mistaken(self) -> bool:
        """Whether tries failed because of tests that fail without what was tried, too.

        What was accepted can need a test that did not seem to reach it: that goes back now,
        or every try with that test would fail. Other tests have another name each time, or
        need a test that runs before them.
        """
        suspects = self.runner.blamed() & self.tests - self._alone
        sources = self._sources(self.accepted, blank=True, new=[])
        if not suspects or sources is None:
            return False
        self.runner.prepare(sources, 2)
        failing = self.runner.still_failing(sources, suspects)
        if not failing:
            return False
        anyway, missing = self.runner.unsteady(failing)
        if self._is_over():
            return False  # maybe that was stopped half way: the last check tells
        self._alone |= anyway | (failing & self._always)
        self._drop(missing)
        self._known = {key: passed for key, passed in self._known.items() if passed}
        needed = failing - self._alone - missing
        if needed:
            self._always |= needed
            candidates, self.accepted = self.accepted, []
            self._repair(candidates)
        return True

    def _repair(self, candidates: Group) -> None:
        """Take back what the tests need, also when there is no time to look for more."""
        checking, self._checking = self._checking, True
        self._settle([candidates])
        self._checking = checking

    def stop_looking(self) -> None:
        """From another thread: what was found is checked, and that is all."""
        self.enough = True
        if not self._checking:
            self.runner.interrupt()

    def _is_over(self) -> bool:
        if not self.enough or self._checking:
            return False
        self.complete = False
        return True

    def _drop(self, tests: frozenset[str]) -> None:
        self.dropped |= tests
        self.tests -= tests
        self._always -= tests
        if not self.tests - self.runner.also:
            raise ZavorraError("no test passes every time, so none can judge the change")

    def never_ran(self, piece: Piece) -> bool:
        ran = self.baseline.ran.get(piece.file.real, set())
        return not piece.body & ran

    def _idle(self, pieces: Iterable[Piece]) -> Iterable[Piece]:
        """The largest pieces that no test runs: most can go in a single try."""
        for piece in pieces:
            if piece.kind != "if" and self.never_ran(piece):
                yield piece
            else:
                yield from self._idle(piece.children)

    def _open(
        self, pieces: Iterable[Piece], gone: Mapping[ChangedFile, Set[int]] | None = None
    ) -> Group:
        """Leave out what an accepted piece already covers."""
        gone = self._gone() if gone is None else gone
        return [p for p in pieces if not (p.deleted & self.files[p.file].judged) <= gone[p.file]]

    def _gone(self) -> dict[ChangedFile, set[int]]:
        gone: dict[ChangedFile, set[int]] = {file: set() for file in self.files}
        for piece in self.accepted:
            gone[piece.file] |= piece.deleted & self.files[piece.file].judged
        return gone

    def _chunks(self, pieces: Group) -> list[Group]:
        size = max(1, -(-len(pieces) // self.jobs))
        return [pieces[i : i + size] for i in range(0, len(pieces), size)]

    def _settle(self, groups: list[Group], deeper: bool = True, whole: bool = False) -> None:
        """Accept what can go. `whole`: each group goes with all it has, or not at all."""
        while groups and not self._is_over():
            gone = self._gone()
            groups = [g for group in groups if (g := self._open(group, gone))]
            self.runner.prepare(self._sources(self.accepted, True, []) or {}, len(groups))
            if lost := self.runner.lost():  # they had another name, or need what is gone
                self._drop(self.runner.unsteady(lost)[1])
            results = list(self._pool.map(lambda g: self._try([*self.accepted, *g], g), groups))
            winners = [g for g, ok in zip(groups, results, strict=True) if ok]
            losers = [g for g, ok in zip(groups, results, strict=True) if not ok]
            together = [piece for group in winners for piece in group]
            if len(winners) > 1 and not self._try([*self.accepted, *together], together):
                for group in winners:
                    if self._is_over() or self._try([*self.accepted, *group], group):
                        self.accepted.extend(group)
                    else:
                        losers.append(group)
            else:
                self.accepted.extend(together)
            self.progress(sum(map(len, self._gone().values())))
            if losers and not self._is_over() and self._mistaken():
                groups = losers
            elif whole:
                return
            else:
                groups = [part for group in losers for part in self._split(group, deeper)]

    def _split(self, group: Group, deeper: bool) -> list[Group]:
        if len(group) > 1:
            half = len(group) // 2
            return [group[:half], group[half:]]
        piece = group[0]
        self._refused.append(piece)
        if not deeper or self.enough:
            return []
        if piece.definition and self.never_ran(piece) and self._is_used(piece):
            return []  # something no test reaches calls it: an empty function would be worse
        return [piece.children] if piece.children else []

    def _is_used(self, piece: Piece) -> bool:
        others = [p for p in self.accepted if p.file is piece.file]
        return (
            self.files[piece.file].is_used(piece, others)
            or self._sources([*self.accepted, piece], blank=True, new=[piece]) is None
        )

    def _again(self) -> None:
        """What only the pieces now gone were using can go too."""
        done = 0
        while len(self.accepted) > done:
            fresh, done = self.accepted[done:], len(self.accepted)
            scopes = {(piece.file, piece.scope) for piece in fresh if piece.scope}
            inside = {id(piece) for piece in fresh}
            words = {word for piece in fresh for word in piece.words}
            names = {name for piece in fresh for name in piece.names}
            rare = {word for word, times in self._left(words).items() if times <= RARE}
            retry = [
                piece
                for piece in self._open(self._refused)
                if (piece.file, piece.scope) in scopes
                or any(id(part) in inside for part in piece.walk())
                or (
                    (piece.names & (names if piece.definition else words))
                    and (piece.definition or not self._is_mentioned(piece))
                )
                or (piece.names if piece.children else piece.words) & rare
            ]
            self._refused = [p for p in self._refused if p not in retry]
            self._settle([[piece] for piece in retry], deeper=False)
            if len(self.accepted) < done:
                return  # some went back: whatever is left to find, it is not worth a loop

    def _bound(self) -> None:
        """A variable and all that uses it, when no test but only a compiler or a linter minds.

        Each of them alone is refused: the name would be unknown, or nothing would read it.
        """
        refused = self._open(self._refused)
        groups, seen = [], set()
        for piece in refused:
            if piece.scope is None or piece.definition or not piece.names:
                continue
            group = self._with_uses(piece, refused)
            key = frozenset(map(id, group))
            if 1 < len(group) <= MANY_USES and key not in seen:
                seen.add(key)
                groups.append(group)
        done = len(self.accepted)
        for start in range(0, len(groups), self.jobs):
            self._settle(groups[start : start + self.jobs], whole=True)
        if len(self.accepted) > done:
            self._again()

    def _with_uses(self, piece: Piece, refused: Group) -> Group:
        """Or nothing, when some of it is what a test needs, or cannot go at all."""
        names, group, gone = set(piece.names), [piece], set(piece.deleted)
        assert piece.scope is not None
        inside = [
            other
            for other in refused
            if other.file is piece.file
            and other is not piece
            and piece.scope[0] <= other.start
            and other.end <= piece.scope[1]
        ]
        for other in sorted(inside, key=lambda each: (each.start, -each.end)):
            if other.deleted <= gone or not other.words & names:
                continue
            if self._is_style(other) and not _RETURN.match(other.file.lines[other.start - 1]):
                names |= other.names
                group.append(other)
                gone |= other.deleted
        gone |= self._gone()[piece.file]
        for n in range(piece.scope[0], piece.scope[1] + 1):
            if n not in gone and names.intersection(WORD.findall(piece.file.lines[n - 1])):
                return []
        return group

    def _is_style(self, piece: Piece) -> bool:
        """Whether every test that ran without it has passed."""
        why = self._why.get(id(piece), frozenset())
        return bool(why) and why <= self.runner.also

    def _look_again(self) -> bool:
        """What only tests have kept that turned out to fail now and then can go, perhaps."""
        kept = [
            piece
            for piece in self._open(self._refused)
            if (why := self._why.get(id(piece))) and why <= self.dropped
        ]
        if not kept or self.enough:
            return False
        self._checking = False
        self._refused = [piece for piece in self._refused if piece not in kept]
        done = len(self.accepted)
        self._settle([[piece] for piece in kept])
        self._again()
        return len(self.accepted) > done

    def _left(self, words: set[str], piece: Piece | None = None) -> Counter[str]:
        """On how many lines each word still is, without what is gone and without `piece`."""
        gone = self._gone()
        if piece:
            gone[piece.file] |= piece.deleted
        found: Counter[str] = Counter()
        for file in self.files:
            for n, line in enumerate(file.lines, 1):
                if n not in gone[file]:
                    found.update(words.intersection(WORD.findall(line)))
        return found

    def _is_mentioned(self, piece: Piece) -> bool:
        return piece.scope is not None or bool(self._left(set(piece.names), piece))

    def _confirm(self) -> None:
        """Run every test on the result; when some fail, find which pieces they need."""
        self._checking = True
        self._shake()
        while self.accepted:
            failing, unlucky = self._run_everything()
            if failing and not self._compared:
                self._compared = True
                failing_anyway, missing = self.runner.unsteady(self.tests)
                self._drop(failing_anyway | missing)
                failing -= self.dropped
            if failing:  # the same run again, for a test that fails now and then
                failing &= self._run_everything(once=True)[0]
            if not failing:
                if not (unlucky := self._only_unlucky(unlucky - self.dropped)):
                    return
                self._take_back(unlucky, OTHER_SEED)
                continue
            before = self.accepted
            if not self._take_back(failing, SEED):
                fresh = failing - self._always - self._alone
                # Nothing new to learn from: trust no selection.
                self._always = self._always | fresh if fresh else self.tests
                candidates, self.accepted = self.accepted, []
                if not fresh:
                    self._known.clear()
                    candidates = candidates[: len(candidates) // 2]
                self._repair(candidates)
            self._doubt(failing, before)

    def _doubt(self, failing: frozenset[str], before: Group) -> None:
        """When much of `before` went back: do these tests fail with nothing gone, too?

        One that passed until now and fails from some moment on, such as on a busy machine or
        when a file of its own is full, would take back all there is.
        """
        left = {id(piece) for piece in self.accepted}
        if sum(id(piece) not in left for piece in before) < 2:
            return
        anyway, missing = self.runner.unsteady(self.tests)
        if failing & (anyway | missing):
            self._drop(anyway | missing)
            self.accepted = before

    def _shake(self) -> None:
        """Run the tests that reach what is gone some more times, each with other random numbers.

        A test that passes only now and then without a line needs that line.
        """
        for _ in range(3):
            tests = self._tests_for(self.accepted)
            seconds = sum(self.baseline.times.get(test, 0) for test in tests)
            times = min(CHANCES, int(MAX_SHAKE * self.jobs / max(seconds, 0.1)))
            sources = self._sources(self.accepted, blank=True)
            if not tests or not times or sources is None or not self.runner.is_fast(sources):
                return
            failing = self._sometimes(sources, tests, times)
            if not failing:
                return
            by_themselves = self._sometimes(self.without([]) or {}, failing, CHANCES)
            self._drop(by_themselves)
            before = self.accepted
            self._take_back(failing - by_themselves, SEED)
            self._doubt(failing - by_themselves, before)

    def _sometimes(
        self, sources: dict[Path, str], tests: frozenset[str], times: int
    ) -> frozenset[str]:
        """Those that fail at least once."""
        runs = self._pool.map(lambda _: self.runner.seen_failing(sources, tests), range(times))
        return frozenset().union(*runs)

    def _take_back(self, failing: frozenset[str], seed: str) -> bool:
        """Put back what makes these tests fail, though they passed when it went.

        They leave something to chance, or need what they did not seem to reach. So only they
        run, some more times, to find out which pieces those are. False: that cannot tell.
        """
        reached = [piece for piece in self.accepted if self.reaching(piece) & failing]
        again = bool(failing & self._taken_back)
        if again and not reached:
            return False
        # What they do not reach comes later: some need it all the same.
        others = {id(piece) for piece in reached}
        suspects = reached + [p for p in self.accepted if not again and id(p) not in others]
        inside = {id(piece) for piece in suspects}
        self.accepted = [piece for piece in self.accepted if id(piece) not in inside]
        if again:
            return True  # it has not helped before
        self._taken_back |= failing

        def fails(group: Group, times: int) -> int:
            sources = self._sources([*self.accepted, *group])
            if sources is None:
                return times
            runs = self._pool.map(
                lambda _: self.runner.failing(sources, failing, stop=seed == SEED, seed=seed),
                range(times),
            )
            return sum(map(bool, runs))

        seconds = self.baseline.collected + sum(self.baseline.times.get(t, 0) for t in failing)
        times = max(2, min(CHANCES, int(MAX_SHAKE * self.jobs / max(seconds, 0.1))))
        times = 1 if seed != SEED else times
        if fails(suspects, times) == times:
            times = min(times, 2)  # nothing is left to chance: another test hid it
        groups, refused, news, opened = [suspects], list[Piece](), False, set[int]()
        while groups:
            group = groups.pop(0)
            if not fails(group, 1) and not (times > 1 and fails(group, times - 1)):
                self.accepted.extend(group)
                news = True
            elif len(group) > 1:
                half = len(group) // 2
                groups[:0] = [group[:half], group[half:]]
            else:
                refused.extend(group)
                inner = group[0].children
                if inner and not self.enough and id(group[0]) not in opened:
                    opened.add(id(group[0]))  # some of what is in it can go, perhaps
                    groups.insert(0, inner)
            if not groups and news:  # some can go only after others
                groups, refused, news = [[piece] for piece in refused], [], False
        return True

    def _run_everything(self, once: bool = False) -> tuple[frozenset[str], frozenset[str]]:
        """The tests that fail with the result, and those that do when sets have another order.

        One that passes only now and then could have let go something that it needs.
        """
        sources = self._sources(self.accepted)
        if sources is None:
            return self.tests, frozenset()
        if once:
            return self.runner.failing(sources, self.tests, whole=True), frozenset()
        reaching = self._tests_for(self.accepted)  # the others have nothing to do with sets
        first, second = self._pool.map(
            lambda run: run[0] and self.runner.failing(sources, run[0], seed=run[1], whole=True),
            ((self.tests, SEED), (reaching, OTHER_SEED)),
        )
        return first, second

    def _only_unlucky(self, failing: frozenset[str]) -> frozenset[str]:
        """Those of `failing` that fail again, and do not when nothing is gone."""
        if failing:
            sources = self._sources(self.accepted) or {}
            failing = self.runner.failing(sources, failing, seed=OTHER_SEED)
        if failing:
            failing -= frozenset().union(*self.runner.unsteady(failing, OTHER_SEED))
        if failing and not any(self.reaching(piece) & failing for piece in self.accepted):
            self._drop(failing)  # nothing that is gone is what they need
            return frozenset()
        return failing

    def _sources(
        self, pieces: Group, blank: bool = False, new: Group | None = None
    ) -> dict[Path, str] | None:
        """The files without `pieces`. With `blank`, all of them, for `prepare` and tries.

        Only the `new` pieces can leave a name undefined, when they are told apart.
        """
        sources = {}
        for file, parts in self.files.items():
            mine = [p for p in pieces if p.file is file]
            if blank and not mine:
                sources[file.path] = file.source
            elif mine:
                key = (file, blank, frozenset(map(id, mine)))
                fresh = None if new is None else [p for p in new if p.file is file]
                if fresh == [] and key in self._rendered:
                    sources[file.path] = self._rendered[key]
                    continue
                source = parts.render(mine, blank)
                if source is None or parts.leaves_undefined(source, fresh):
                    return None
                if fresh == []:
                    self._rendered[key] = source
                sources[file.path] = source
        return None if new != [] and self._is_broken(sources) else sources

    def _try(self, pieces: Group, new: Group) -> bool:
        if self._is_over():
            return False
        sources = self._sources(pieces, blank=True, new=new)
        if sources is None:
            if len(new) == 1:
                self._why[id(new[0])] = frozenset(self.runner.also)
            return False
        tests = self._tests_for(new)
        if not tests:
            return True  # nothing reaches it; the run at the end has the last word
        key = (tuple(sorted((str(p), s) for p, s in sources.items())), tests)
        if key not in self._known:
            self._known[key] = self.runner.passes(sources, tests, all(piece.scope for piece in new))
            if len(new) == 1 and not self._known[key]:
                self._why[id(new[0])] = self.runner.reasons()
        return self._known[key]

    def reaching(self, piece: Piece) -> frozenset[str]:
        """The tests that run the function that `piece` is in."""
        return self._tests_for([piece])

    def without(self, pieces: Group) -> dict[Path, str] | None:
        """All the files without `pieces`, each line where it was. None: that cannot work."""
        return self._sources(pieces, blank=True)

    def _tests_for(self, pieces: Group) -> frozenset[str]:
        tests: set[str] = set(self._always)
        for piece in pieces:
            path = piece.file.real
            if path not in self.baseline.loaded:
                continue
            first, last = piece.scope or (piece.start, piece.end)
            found: set[str] = set()
            for line in range(first, last + 1):
                found |= self.baseline.tests.get((path, line), set())
            if piece.scope is None:
                everyone = self._importers[path]
                if not piece.definition:
                    found = everyone or set(self.baseline.passed)
                elif not found:
                    # Enough to see that the module can still be imported.
                    found = {min(everyone or self.baseline.passed)}
            tests |= found
        if self._always >= self.tests:
            return self.tests
        return frozenset(tests) & self.tests - self._alone
