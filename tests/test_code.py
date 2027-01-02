"""Each language in pieces, with a made up test: so without any of their tools."""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest

from zavorra.changes import read_change
from zavorra.judge import judges
from zavorra.languages import toolchain
from zavorra.languages.grammar import language_of
from zavorra.languages.suite import _told
from zavorra.report import _places
from zavorra.runner import Baseline
from zavorra.search import Search

Check = Callable[[dict[Path, str]], bool]


class MadeUp:
    """One test, that passes when `check` says so."""

    def __init__(self, check: Check, files: dict[Path, str]) -> None:
        self.check = check
        self.files = files
        self.runs = 0
        self.blind: list[str] = []
        self.also: set[str] = set()
        self.why: frozenset[str] = frozenset()

    def failing(self, sources, tests, stop=False, *, seed="", whole=False):
        self.runs += 1
        return frozenset() if self.check({**self.files, **sources}) else tests

    def passes(self, sources, tests, inside=True):
        return not self.failing(sources, tests)

    still_failing = seen_failing = failing

    def unsteady(self, tests, seed=""):
        return frozenset(), frozenset()

    def is_fast(self, sources):
        return True

    def lost(self):
        return frozenset()

    def blamed(self):
        return frozenset()

    def reasons(self):
        return self.why

    def prepare(self, base, tries):
        pass

    interrupt = stop = lost


def shrink(
    project, check: Check = lambda sources: True, made: type[MadeUp] = MadeUp, *more: str
) -> dict[str, str]:
    """What is left of each file that changed. `more`: what there is to pass besides the test."""
    change = read_change(project.root, "HEAD")
    (judge,) = judges(
        change, project.root, python="python", args=[], jobs=1, examples=False, only=[],
        command=None, say=print,
    )  # fmt: skip
    files = {parts.file.path: parts.file.source for parts in judge.files}
    lines = {
        os.path.realpath(path): set(range(1, source.count("\n") + 2))
        for path, source in files.items()
    }
    baseline = Baseline(
        frozenset({"test", *more}), 0.0, frozenset(lines), ran=lines,
        tests={(path, n): {"test", *more} for path, some in lines.items() for n in some},
    )  # fmt: skip
    search = Search(judge.files, baseline, made(check, files), 1, is_broken=judge.is_broken())
    accepted = search.run()
    left = {}
    for parts in judge.files:
        source = parts.render([piece for piece in accepted if piece.file is parts.file])
        assert source is not None
        assert parts.file.name.endswith(".py") or parts.can_read(source)
        left[parts.file.name] = source
    return left


def text(source: str) -> str:
    return dedent(source).lstrip("\n")


MARK = re.compile(r" *(?://|#) -$")

# The lines that end in a mark go, when the test needs all the others.
SAMPLES = {
    "a.js": """
        import fs from 'node:fs';
        import path from 'node:path';  // -
        import { a, b } from './b.js';

        const limit = 10;
        const spare = path.sep;  // -

        export function read(name, { strict = false } = {}) {
          if (!name) {  // -
            throw new Error('no name');  // -
          }  // -
          try {  // -
            return fs.readFileSync(name, 'utf8').slice(0, limit);
          } catch (error) {  // -
            return null;  // -
          }  // -
        }

        export const twice = (x) => {
          console.assert(x);
          const y = a(x);
          y.seen = true;  // -
          return b(y) * 2;
        };

        function choose(kind) {
          switch (kind) {
            case 'one':
              return 1;
            case 'two':  // -
              return 2;  // -
            default:
              return 3;
          }
        }

        export class Box {
          #items = [];
          size = 0;  // -

          static of(...items) {
            const box = new Box();
            for (const item of items) {
              box.#items.push(item);
            }
            return box;
          }

          get length() {  // -
            return this.#items.length;  // -
          }  // -

          first() {
            return choose(this.#items[0]);
          }
        }
    """,
    "a.tsx": """
        import { useState } from 'react';
        import type { Item } from './item';

        interface Props {
          items: Item[];
          onPick?: (item: Item) => void;
        }

        export function List({ items, onPick }: Props): JSX.Element {
          const [picked, setPicked] = useState<Item | null>(null);
          const count: number = items.length;  // -
          function pick(item: Item) {
            setPicked(item);
            if (onPick) {  // -
              onPick(item);
            }  // -
          }
          if (items.length === 0) {  // -
            return <p>Nothing</p>;  // -
          }  // -
          return (
            <ul className={picked ? 'some' : 'none'}>
              {items.map((item) => (
                <li key={item.id} onClick={() => pick(item)}>{item.name}</li>
              ))}
            </ul>
          );
        }
    """,
    "src/main/java/A.java": """
        package shop;

        import java.util.ArrayList;
        import java.util.List;
        import java.util.Objects;  // -

        public final class A implements Comparable<A> {
            private static final int LIMIT = 10;
            private final List<Integer> prices = new ArrayList<>();
            private int changes;  // -

            public A(int first) {
                this.changes = 0;  // -
                prices.add(first);
            }

            public int total() {
                int sum = 0;
                for (int price : prices) {
                    if (price < 0) {  // -
                        continue;  // -
                    }  // -
                    sum += price;
                }
                return Math.min(sum, LIMIT);
            }

            @Override
            public int compareTo(A other) {
                return Integer.compare(total(), other.total());
            }

            @Override  // -
            public int hashCode() {  // -
                return Objects.hash(prices);  // -
            }  // -
        }
    """,
    "A.cs": """
        using System;
        using System.Collections.Generic;

        namespace Shop;

        public class A
        {
            private readonly List<int> prices = new();

            public int Count => prices.Count;  // -

            public void Add(int price)
            {
                if (price < 0)
                {
                    throw new ArgumentException("negative");
                }
                else if (price > 1000)  // -
                {  // -
                    throw new ArgumentException("too much");  // -
                }  // -
                prices.Add(price);
            }

            public int Total()
            {
                var sum = 0;
                try  // -
                {  // -
                    foreach (var price in prices)
                    {
                        sum += price;
                    }
                }  // -
                catch (OverflowException)  // -
                {  // -
                    sum = int.MaxValue;  // -
                }  // -
                return sum;
            }
        }
    """,
    "a.go": """
        package shop

        import (
        \t"errors"
        \t"fmt" // -
        \t"strings"
        )

        // ErrName is for an empty name.
        var ErrName = errors.New("no name")

        type Box struct {
        \titems []string
        \tseen  int // -
        }

        func (b *Box) String() string { // -
        \treturn fmt.Sprintf("%v", b.items) // -
        } // -

        func (b *Box) Add(name string) error {
        \tname = strings.TrimSpace(name)
        \tif name == "" {
        \t\treturn ErrName
        \t}
        \tb.items = append(b.items, name)
        \tb.seen++ // -
        \treturn nil
        }

        func Parse(text string) (*Box, error) {
        \tbox := &Box{}
        \tfor _, name := range strings.Split(text, ",") {
        \t\tif err := box.Add(name); err != nil {
        \t\t\treturn nil, err
        \t\t}
        \t}
        \tswitch len(box.items) {
        \tcase 1:
        \t\treturn box, nil
        \tcase 2: // -
        \t\tbox.items = box.items[:1] // -
        \t}
        \treturn box, nil
        }
    """,
    "src/a.rs": """
        use std::collections::HashMap;
        use std::fmt; // -

        #[derive(Debug, Clone)]
        pub struct Cart {
            prices: HashMap<String, u32>,
        }

        impl fmt::Display for Cart { // -
            fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { // -
                write!(f, "{}", self.prices.len()) // -
            } // -
        } // -

        impl Cart {
            pub fn add(&mut self, name: &str, price: u32) -> Result<(), String> {
                if name.is_empty() {
                    return Err("no name".to_string());
                }
                if price > 1_000 { // -
                    return Err("too much".to_string()); // -
                } // -
                self.prices.insert(name.to_string(), price);
                Ok(())
            }

            pub fn kind(&self) -> &'static str {
                match self.prices.len() {
                    0 => "empty",
                    1 => "one", // -
                    _ => "many",
                }
            }
        }
    """,
    "src/A.php": """
        <?php

        declare(strict_types=1);

        namespace Shop;

        use InvalidArgumentException;
        use RuntimeException; // -

        final class A
        {
            private array $prices = [];
            private ?string $note = null; // -

            public function add(int $price): self
            {
                if ($price < 0) {
                    throw new InvalidArgumentException('negative');
                } elseif ($price > 1000) { // -
                    throw new RuntimeException('too much'); // -
                }
                $this->prices[] = $price;
                return $this;
            }

            public function total(): int
            {
                $sum = 0;
                foreach ($this->prices as $price) {
                    $sum += $price;
                }
                $count = count($this->prices); // -
                return $sum;
            }
        }
    """,
    "lib/a.rb": """
        require 'set'
        require 'json' # -

        module Shop
          LIMIT = 10
          OLD = 5 # -

          class A
            attr_reader :prices

            def initialize(first)
              @prices = [first]
            end

            def total
              sum = 0
              prices.each do |price|
                next if price.nil? # -
                sum += price
              end
              unless sum > 0 # -
                return 0 # -
              end # -
              begin # -
                sum = Integer(sum)
              rescue ArgumentError => e # -
                puts e # -
              end # -
              [sum, LIMIT].min
            rescue TypeError # -
              0 # -
            end

            def to_json(*args) # -
              JSON.generate(prices, *args) # -
            end # -
          end
        end
    """,
    "a.c": """
        #include <stdio.h>
        #include <string.h>

        #define LIMIT 10

        static int seen; // -

        static int length(const char *text)
        {
            if (text == NULL) { // -
                return 0; // -
            } // -
            return (int)strlen(text);
        }

        int cut(char *text)
        {
            int n = length(text);
            seen++; // -
            while (n > LIMIT) {
                text[--n] = 0;
            }
            return n;
        }
    """,
    "a.cpp": """
        #include <stdexcept>
        #include <vector>

        namespace shop {

        template <typename T>
        class Box {
         public:
          void add(T item) {
            if (items.size() > 100) { // -
              throw std::length_error("full"); // -
            } // -
            items.push_back(item);
          }

          bool empty() const { // -
            return items.empty(); // -
          } // -

          T first() const { return items.at(0); }

         private:
          std::vector<T> items;
        };

        } // namespace shop
    """,
}


@pytest.mark.parametrize("name", SAMPLES)
def test_only_the_lines_with_a_mark_go(project, name):
    project.commit()
    lines = text(SAMPLES[name]).split("\n")
    kept = [line for line in lines if not MARK.search(line)]
    project.write(name, "\n".join(MARK.sub("", line) for line in lines))
    needed = Counter(line.strip() for line in kept if line.strip())

    def check(sources):
        (source,) = sources.values()
        return needed <= Counter(line.strip() for line in source.split("\n"))

    left = shrink(project, check)[name]
    assert [line.strip() for line in left.split("\n") if line.strip()] == [
        line.strip() for line in kept if line.strip()
    ]
    assert "\n\n\n" not in left


@pytest.mark.parametrize("name", SAMPLES)
def test_any_piece_alone_leaves_what_can_be_read(project, name):
    project.commit()
    project.write(name, "\n".join(MARK.sub("", x) for x in text(SAMPLES[name]).split("\n")))
    change = read_change(project.root, "HEAD")
    (judge,) = judges(
        change, project.root, python=None, args=[], jobs=1, examples=False, only=[], command=None,
        say=print,
    )  # fmt: skip
    (parts,) = judge.files
    some = [piece for top in parts.statements for piece in top.walk()]
    assert len(some) > 5
    for piece in some:
        source = parts.render([piece])
        assert source is None or (parts.can_read(source) and source != parts.file.source)


@pytest.mark.parametrize("name", SAMPLES)
def test_what_is_laid_out_differently_is_not_new(project, name):
    source = "\n".join(MARK.sub("", line) for line in text(SAMPLES[name]).split("\n"))
    project.write(name, source)
    project.commit()
    start = source.index("\n\n", source.index("{" if "{" in source else "module"))
    inside = re.sub(r"(?m)^(?=[ \t]*\S)(?!#)", "  ", source[start:])
    if name.endswith((".php", ".js", ".tsx")):
        inside = re.sub(r"\(!?", lambda found: found[0] + " ", inside)
    project.write(name, source[:start] + inside)
    change = read_change(project.root, "HEAD")
    assert change.files or "\n\n" not in inside
    found = judges(
        change, project.root, python=None, args=[], jobs=1, examples=False, only=[], command=None,
        say=print,
    )  # fmt: skip
    assert found == []


# Every test passes whatever goes: what stays is there because something else needs it.
GUARDS = {
    "python": (
        "app.py",
        """
        def used(x):
            return x + 1


        def unused(x):
            return x + 2


        class A:
            def called(self):
                return 1

            def never(self):
                return 2
        """,
        {"old.py": "from app import used\n\n\ndef f(a):\n    return used(a.called())\n"},
        ["def used(x):", "class A:", "def called(self):"],
        ["def unused(x):", "def never(self):"],
    ),
    "javascript": (
        "src/a.js",
        """
        export function used(x) {
          return x + 1;
        }

        export function unused(x) {
          return x + 2;
        }

        export class A {
          called() {
            return 1;
          }

          never() {
            return 2;
          }
        }
        """,
        {
            "src/old.js": "import { used, A } from './a.js';\n"
            "export const f = () => used(new A().called());\n"
        },
        ["export function used(x) {", "export class A {", "called() {"],
        ["export function unused(x) {", "never() {"],
    ),
    "common": (
        "src/a.js",
        """
        function used(x) {
          return x + 1;
        }

        function unused(x) {
          return x + 2;
        }

        module.exports = {
          used,
          unused,
        };
        """,
        {"src/old.js": "const a = require('./a');\nmodule.exports = () => a.used(1);\n"},
        ["function used(x) {", "  used,"],
        ["function unused(x) {", "  unused,"],
    ),
    "php": (
        "src/A.php",
        """
        <?php

        namespace Shop;

        class A
        {
            const LIMIT = 3;
            const OLD = 4;

            public function called()
            {
                return 1;
            }

            public function never()
            {
                return 2;
            }
        }
        """,
        {"src/Old.php": "<?php\n\nfunction f($a)\n{\n    return $a->called() + A::LIMIT;\n}\n"},
        ["class A", "public function called()", "const LIMIT = 3;"],
        ["public function never()", "const OLD = 4;"],
    ),
    "ruby": (
        "lib/a.rb",
        """
        class A
          LIMIT = 3
          OLD = 4

          def called
            1
          end

          def never
            2
          end
        end
        """,
        {"lib/old.rb": "def f(a)\n  a.called + A::LIMIT\nend\n"},
        ["class A", "def called", "LIMIT = 3"],
        ["def never", "OLD = 4"],
    ),
}


@pytest.mark.parametrize("name", GUARDS)
def test_what_untested_code_uses_stays(project, name):
    path, source, others, stays, goes = GUARDS[name]
    for other, content in others.items():
        project.write(other, content)
    project.commit()
    project.write(path, source)
    left = shrink(project)[path]
    lines = [line.strip() for line in left.split("\n")]
    assert [line for line in stays if line.strip() not in lines] == []
    assert [line for line in goes if line.strip() in lines] == []


@pytest.mark.parametrize(
    ("name", "source", "needed", "stays"),
    [
        (
            "a.php",
            "<?php\n\nfunction f($items)\n{\n    $sum = 0;\n    $spare = 1;\n"
            "    foreach ($items as $item) {\n        $sum += $item;\n    }\n    return $sum;\n}\n",
            ["$sum += $item;", "return $sum;"],
            ["$sum = 0;"],
        ),
        (
            "a.rb",
            "class A\n  def initialize\n    @sum = 0\n    @spare = 1\n  end\n\n"
            "  def add(x)\n    @sum += x\n  end\nend\n",
            ["@sum += x"],
            ["@sum = 0"],
        ),
        (
            "a.js",
            "export function f(items) {\n  let sum = 0;\n  let spare = 1;\n"
            "  for (const item of items) {\n    sum += item;\n  }\n  return sum;\n}\n",
            ["sum += item;", "return sum;"],
            ["let sum = 0;"],
        ),
    ],
)
def test_a_variable_that_something_uses_stays(project, name, source, needed, stays):
    project.commit()
    project.write(name, source)

    def check(sources):
        (left,) = sources.values()
        return all(line in left for line in needed)

    left = shrink(project, check)[name]
    assert all(line in left for line in stays)
    assert "spare" not in left


def test_each_suffix_has_its_language():
    names = ["a.js", "a.mjs", "a.ts", "a.tsx", "A.java", "A.cs", "a.go", "a.rs", "a.php", "a.rb",
             "a.c", "a.h", "a.cpp", "a.hpp"]  # fmt: skip
    found = [language_of(name) for name in names]
    assert [language.name if language else None for language in found] == [
        "JavaScript", "JavaScript", "TypeScript", "TypeScript", "Java", "C#", "Go", "Rust", "PHP",
        "Ruby", "C", "C++", "C++", "C++",
    ]  # fmt: skip
    assert language_of("a.py") is None


def test_no_blank_line_is_left_over(project):
    project.write("a.go", "package a\n")
    project.commit()
    project.write(
        "a.go",
        "package a\n\nfunc f(x int) int {\n\tif x > 0 {\n\n\t\tx++\n\n\t\tx--\n\n\t}\n\n"
        "\treturn x\n}\n"
        "\n\nfunc g() {}\n\n\nfunc h() {}\n",
    )
    change = read_change(project.root, "HEAD")
    (judge,) = judges(
        change, project.root, python=None, args=[], jobs=1, examples=False, only=[], command=None,
        say=print,
    )  # fmt: skip
    (parts,) = judge.files
    found = {
        (piece.kind, parts.file.lines[piece.start - 1].strip()): piece
        for top in parts.statements
        for piece in top.walk()
    }
    gone = [found["if", "if x > 0 {"], found["delete", "x++"], found["delete", "func g() {}"]]
    assert parts.render(gone) == (
        "package a\n\nfunc f(x int) int {\n\tx--\n\n\treturn x\n}\n\n\nfunc h() {}\n"
    )


def test_an_error_is_the_same_in_each_copy(tmp_path):
    check = toolchain.Check("build", ("build",), errors=r"^(\S+):\d+: (.*)$")
    first, second = (SimpleNamespace(path=tmp_path / name) for name in ("copy1", "copy2"))
    known = _told(check, f"{first.path}/a.java:3: no such name\n", first)
    assert known == _told(check, f"{second.path}/a.java:5: no such name\n", second)
    assert sum(known.values()) == 1


# Code for another system, or with an option that is off: no run sees all of it.
ELSEWHERE = {
    "a.rs": """
        fn f(x: E) -> u8 {
            let spare = 1;
            if cfg!(windows) {
                stay();
            }
            match x {
                #[cfg(feature = "b")]
                E::B => stay(),
                _ => 2,
            }
        }

        #[inline]
        #[cfg(unix)]
        fn stay() {}
    """,
    "a.go": """
        package a

        func f() {
        \tspare := 1
        \tif runtime.GOOS == "windows" {
        \t\tstay()
        \t}
        }
    """,
    "a.js": """
        export function f() {
          const spare = 1;
          if (process.platform === 'win32') {
            stay();
          }
        }
    """,
    "a.cs": """
        class A
        {
            void F()
            {
                int spare = 1;
        #if NET8_0
                stay();
        #else
                stay(1);
        #endif
            }
        }
    """,
    "a.h": """
        #ifndef A_H
        #define A_H

        static int spare;

        #ifdef _WIN32
        int stay(void);
        #endif

        #endif
    """,
    "a.php": """
        <?php

        function f()
        {
            $spare = 1;
            if (PHP_VERSION_ID < 80100) {
                stay();
            }
        }
    """,
    "a.rb": """
        def f
          spare = 1
          stay if RUBY_VERSION < '3'
        end
    """,
}


@pytest.mark.parametrize("name", ELSEWHERE)
def test_code_for_another_system_stays(project, name):
    project.commit()
    project.write(name, ELSEWHERE[name])
    before = project.read(name)
    left = shrink(project)[name]
    assert left.count("stay") == before.count("stay")
    assert "spare" not in left


def test_every_part_of_a_piece_is_shown(project):
    """In Go a variable goes with all that uses it, and there can be something between them."""
    project.write("go.mod", "module a\n")
    project.write("a.go", "package a\n")
    project.commit()
    project.write("a.go", """
        package a

        func f(s string) string {
        \tfound := false
        \tfor range s {
        \t\tfound = true
        \t}

        \tprintln(s)
        \tif !found {
        \t\treturn s
        \t}
        \treturn ""
        }
    """)  # fmt: skip
    change = read_change(project.root, "HEAD")
    (judge,) = judges(
        change, project.root, python="python", args=[], jobs=1, examples=False, only=[],
        command=None, say=print,
    )  # fmt: skip
    (parts,) = judge.files
    pieces = [piece for top in parts.statements for piece in top.walk() if piece.start == 4]
    variable = max(pieces, key=lambda piece: len(piece.deleted))
    assert _places(variable, variable.deleted & parts.judged) == [(4, 6, 3), (10, 11, 2)]
    alone = min(pieces, key=lambda piece: len(piece.deleted))
    assert _places(alone, alone.deleted & parts.judged) == [(4, 4, 1)]


class Linted(MadeUp):
    """A linter that wants to see each variable twice, or not at all."""

    def __init__(self, check, files):
        super().__init__(check, files)
        self.also = {"lint"}

    def failing(self, sources, tests, stop=False, *, seed="", whole=False):
        self.why = super().failing(sources, tests) & {"test"}
        words = Counter(re.findall(r"\$\w+", "".join({**self.files, **sources}.values())))
        if not self.why and 1 in words.values():
            self.why = frozenset({"lint"})
        return self.why & tests


def test_a_variable_goes_with_all_that_uses_it(project):
    project.write("a.php", "<?php\n")
    project.commit()
    source = text("""
        <?php

        function total($prices)
        {
            $seen = 1;
            $last = 0;
            $sum = 0;
            foreach ($prices as $price) {
                $sum += $price;
                $last = $price;
            }
            $seen += 1;
            return $sum;
        }
    """)
    project.write("a.php", source)

    def check(sources):
        (now,) = sources.values()
        return "$sum += $price;" in now and "return $sum" in now and "$sum = 0" in now

    left = shrink(project, check, Linted, "lint")["a.php"]
    assert "$seen" not in left
    assert "$last" not in left
    assert check({Path(): left})


class Unsteady(MadeUp):
    """Without one line, a test fails until somebody sees that it fails anyway."""

    known = False

    def failing(self, sources, tests, stop=False, *, seed="", whole=False):
        now = "".join({**self.files, **sources}.values())
        wrong = not self.known and ("seen = 1" not in now or whole)
        self.why = frozenset({"now and then"} if wrong else ())
        return (super().failing(sources, tests) & {"test"} | self.why) & tests

    def unsteady(self, tests, seed=""):
        self.known = True
        return tests & {"now and then"}, frozenset()


def test_what_only_an_unsteady_test_has_kept_goes(project):
    project.write("a.rb", "def f\nend\n")
    project.commit()
    project.write("a.rb", "def f\n  seen = 1\n  other = 2\nend\n")
    left = shrink(project, lambda sources: True, Unsteady, "now and then")
    assert left == {"a.rb": "def f\nend\n"}
