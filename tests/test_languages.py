"""Each language with its own test tool, when this computer has it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from textwrap import dedent
from typing import NamedTuple

import pytest

from zavorra.cli import main
from zavorra.languages.dotnet import DotNet
from zavorra.languages.jvm import Maven


class Sample(NamedTuple):
    programs: list[str]
    files: dict[str, str]  # what is there and does not change
    code: str  # the path of the file that changes
    before: str
    after: str  # a line that ends in `-` can go
    setup: list[str] = []  # noqa: RUF012
    linux: bool = False


def _solution(*projects: str) -> str:
    lines = ["Microsoft Visual Studio Solution File, Format Version 12.00"]
    setup = []
    for number, path in enumerate(projects, 1):
        name, mine = Path(path).stem, f"{{{number:08}-0000-0000-0000-000000000000}}"
        kind = "{9A19103F-16F7-4668-BE54-9A1E7A4F7556}"
        lines += [f'Project("{kind}") = "{name}", "{path}", "{mine}"', "EndProject"]
        for what in ("ActiveCfg", "Build.0"):
            setup.append(f"{mine}.Debug|Any CPU.{what} = Debug|Any CPU")
    lines += ["Global", "GlobalSection(SolutionConfigurationPlatforms) = preSolution"]
    lines += ["Debug|Any CPU = Debug|Any CPU", "EndGlobalSection"]
    lines += ["GlobalSection(ProjectConfigurationPlatforms) = postSolution", *setup]
    return "\n".join([*lines, "EndGlobalSection", "EndGlobal"])


CART_JS = """
    function log(event) {  // -
      events.push(event);  // -
    }  // -
    const events = [];  // -

    export class Cart {
      constructor() {
        this.prices = [];
        this.seen = 0;  // -
      }

      add(price) {
        if (price < 0) {
          throw new Error('negative');
        }
        this.prices.push(price);
        log('add');  // -
        return this;
      }
    }

    export function total(prices, discount = 0) {
      if (!Array.isArray(prices)) {  // -
        return 0;  // -
      }  // -
      return prices.reduce((a, b) => a + b, 0) - discount;
    }
"""
TEST_JS = """
    import { test } from '%s';
    import assert from 'node:assert';
    import { Cart, total } from '../src/cart.js';

    test('adds', () => assert.strictEqual(total([1, 2]), 3));
    test(`takes a discount, ${Math.random()}`, () => assert.strictEqual(total([1, 2], 1), 2));
    test('has prices', () => assert.strictEqual(new Cart().add(3).prices.length, 1));
    test('refuses', () => assert.throws(() => new Cart().add(-3)));
"""
OLD_JS = """
    export function total(prices) {
      return prices.reduce((a, b) => a + b, 0);
    }
"""
PACKAGES = {  # the tests of `cart` do not run from its own folder
    "packages/cart/package.json": """
        {"name": "cart", "type": "module", "scripts": {"test": "node --test missing.test.js"}}
    """,
    "packages/cart/test/cart.test.js": TEST_JS % "node:test",
    "packages/shop/package.json": """
        {"name": "shop", "type": "module", "scripts": {"test": "node --test"},
         "dependencies": {"cart": "*"}}
    """,
    "packages/shop/shop.test.js": "import { test } from 'node:test'; test('shop', () => {});",
}
SAMPLES = {
    "packages": Sample(
        ["node"],
        {
            "package.json": '{"scripts": {"test": "node --test packages/cart/test/cart.test.js"}}',
            **PACKAGES,
        },
        "packages/cart/src/cart.js",
        OLD_JS,
        CART_JS,
    ),
    "node": Sample(
        ["node"],
        {
            "package.json": '{"type": "module", "scripts": {"test": "node --test"}}',
            "test/cart.test.js": TEST_JS % "node:test",
            "test/more.test.js": """
                import { adds } from './tools/adds.js';

                adds([1], 1);
            """,
            "test/tools/adds.js": """
                import { test } from 'node:test';
                import assert from 'node:assert';
                import { total } from '../../src/cart.js';

                export function adds(prices, sum) {
                  test('adds', () => assert.strictEqual(total(prices), sum));
                }
            """,
        },
        "src/cart.js",
        OLD_JS,
        CART_JS,
    ),
    "built": Sample(
        ["node", "npm"],
        {
            "package.json": """
                {"type": "module", "scripts": {"build": "node build.js", "test": "node --test"}}
            """,
            "build.js": """
                import { cpSync } from 'node:fs';
                cpSync('src', 'dist', { recursive: true });
            """,
            ".gitignore": "dist\n",
            "test/cart.test.js": (TEST_JS % "node:test").replace("../src", "../dist"),
        },
        "src/cart.js",
        OLD_JS,
        CART_JS,
        ["node build.js"],
    ),
    "bun": Sample(
        ["bun"],
        {
            "package.json": '{"type": "module", "scripts": {"test": "bun test"}}',
            "test/cart.test.js": TEST_JS % "bun:test",
        },
        "src/cart.js",
        OLD_JS,
        CART_JS,
    ),
    "vitest": Sample(
        ["npm"],
        {
            "package.json": """
                {"name": "cart", "type": "module", "scripts": {"test": "vitest run"},
                 "devDependencies": {"vitest": "^3", "typescript": "^5"}}
            """,
            "tsconfig.json": """
                {"compilerOptions": {"strict": true, "noEmit": true, "target": "es2022",
                 "module": "esnext", "moduleResolution": "bundler", "types": []}}
            """,
            ".gitignore": "node_modules\n",
            "src/cart.test.ts": """
                import { expect, test } from 'vitest';
                import { total } from './cart';

                test('adds', () => expect(total([{ cents: 1 }, { cents: 2 }])).toBe(3));
                test('takes a discount', () => expect(total([{ cents: 3 }], { by: 1 })).toBe(2));
            """,
            "src/page.ts": """
                import { format } from './cart';

                export const page = (cents: number): string => format(cents);
            """,
        },
        "src/cart.ts",
        "export {};\n",
        """
            export interface Price { cents: number }
            interface Discount { by: number }

            const names = new Map<string, string>();  // -

            export function format(cents: number): string {
              return `${cents / 100} EUR`;
            }

            function check(prices: Price[]): void {  // -
              if (prices.length > 1000) {  // -
                throw new Error('too many');  // -
              }  // -
            }  // -

            export function total(prices: Price[], discount?: Discount): number {
              check(prices);  // -
              names.set('last', 'total');  // -
              const sum = prices.reduce((all, price) => all + price.cents, 0);
              return discount ? sum - discount.by : sum;
            }
        """,
        ["npm install --silent --no-audit --no-fund"],
        linux=True,
    ),
    "go": Sample(
        ["go"],
        {
            "go.mod": "module example.com/cart\n\ngo 1.21\n",
            "cart_test.go": """
                package cart

                import (
                	"os"
                	"testing"
                )

                func TestMain(m *testing.M) { os.Exit(m.Run()) }

                func TestTotal(t *testing.T) {
                	if Total([]int{1, 2}, 0) != 3 || Total([]int{1, 2}, 1) != 2 {
                		t.Fatal("wrong")
                	}
                }
            """,
            "cmd/main.go": """
                package main

                import "example.com/cart"

                func main() { println(cart.Format(1)) }
            """,
        },
        "cart.go",
        "package cart\n",
        """
            package cart

            import (
            	"fmt"
            	"sync" // -
            )

            var lock sync.Mutex // -

            // Format is for the program, which has no tests.
            func Format(cents int) string {
            	return fmt.Sprintf("%d EUR", cents/100)
            }

            func check(prices []int) { // -
            	if len(prices) > 1000 { // -
            		panic("too many") // -
            	} // -
            } // -

            func Total(prices []int, discount int) int {
            	lock.Lock() // -
            	defer lock.Unlock() // -
            	check(prices) // -
            	sum := 0
            	for _, price := range prices {
            		sum += price
            	}
            	return sum - discount
            }
        """,
    ),
    "rust": Sample(
        ["cargo"],
        {
            "Cargo.toml": '[package]\nname = "cart"\nversion = "0.1.0"\nedition = "2021"\n',
            ".gitignore": "target\nCargo.lock\n",
            "src/main.rs": 'fn main() {\n    println!("{}", cart::format(1));\n}\n',
            "tests/total.rs": """
                use cart::Cart;

                #[test]
                fn adds() {
                    let mut cart = Cart::default();
                    cart.add(3);
                    assert_eq!(cart.total(1), 2);
                }
            """,
        },
        "src/lib.rs",
        "//! A cart.\n",
        """
            //! A cart.

            use std::collections::HashMap; // -

            pub fn format(cents: i64) -> String {
                format!("{} EUR", cents / 100)
            }

            #[derive(Default)]
            pub struct Cart {
                prices: Vec<i64>,
                notes: HashMap<String, String>, // -
            }

            impl Cart {
                pub fn add(&mut self, price: i64) {
                    if price < 0 { // -
                        panic!("negative"); // -
                    } // -
                    self.prices.push(price);
                }

                pub fn note(&mut self, key: &str, text: &str) { // -
                    self.notes.insert(key.into(), text.into()); // -
                } // -

                pub fn total(&self, discount: i64) -> i64 {
                    self.prices.iter().sum::<i64>() - discount
                }
            }
        """,
        linux=True,
    ),
    "java": Sample(
        ["mvn", "java"],
        {
            "pom.xml": """
                <project xmlns="http://maven.apache.org/POM/4.0.0">
                  <modelVersion>4.0.0</modelVersion>
                  <groupId>com.shop</groupId>
                  <artifactId>cart</artifactId>
                  <version>1</version>
                  <properties>
                    <maven.compiler.source>17</maven.compiler.source>
                    <maven.compiler.target>17</maven.compiler.target>
                    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
                  </properties>
                  <dependencies>
                    <dependency>
                      <groupId>org.junit.jupiter</groupId>
                      <artifactId>junit-jupiter</artifactId>
                      <version>5.10.2</version>
                      <scope>test</scope>
                    </dependency>
                  </dependencies>
                  <build>
                    <plugins>
                      <plugin>
                        <artifactId>maven-surefire-plugin</artifactId>
                        <version>3.2.5</version>
                      </plugin>
                    </plugins>
                  </build>
                </project>
            """,
            ".gitignore": "target\n",
            "src/test/java/com/shop/CartTest.java": """
                package com.shop;

                import static org.junit.jupiter.api.Assertions.*;
                import org.junit.jupiter.api.*;

                class CartTest {
                  @Test void adds() { assertEquals(3, new Cart().total(new int[] {1, 2})); }

                  @Nested class Wrong {
                    @Test void refuses() {
                      assertThrows(RuntimeException.class, () -> new Cart().total(new int[] {-1}));
                    }
                  }
                }
            """,
            "src/main/java/com/shop/Page.java": """
                package com.shop;

                class Page {
                  String show() { return Cart.format(1); }
                }
            """,
        },
        "src/main/java/com/shop/Cart.java",
        "package com.shop;\n\nclass Cart {\n}\n",
        """
            package com.shop;

            import java.util.ArrayList; // -
            import java.util.List; // -

            class Cart {
              private final List<String> events = new ArrayList<>(); // -

              static String format(int cents) {
                return cents / 100 + " EUR";
              }

              int total(int[] prices) {
                int sum = 0;
                for (int price : prices) {
                  if (price < 0) {
                    throw new IllegalArgumentException("negative");
                  }
                  sum += price;
                }
                record("total"); // -
                return sum;
              }

              private void record(String event) { // -
                events.add(event); // -
              } // -
            }
        """,
        linux=True,
    ),
    "csharp": Sample(
        ["dotnet"],
        {
            "Shop.sln": _solution(
                "src/Shop/Shop.csproj",
                "tests/Shop.Tests/Shop.Tests.csproj",
                "tools/Report/Report.csproj",
            ),
            "tools/Report/Report.csproj": """
                <Project Sdk="Microsoft.NET.Sdk">
                  <PropertyGroup>
                    <TargetFramework>net8.0</TargetFramework>
                    <OutputType>Exe</OutputType>
                  </PropertyGroup>
                  <ItemGroup>
                    <ProjectReference Include="../../src/Shop/Shop.csproj" />
                  </ItemGroup>
                </Project>
            """,
            "tools/Report/Program.cs": """
                System.Console.WriteLine(new Shop.Cart().Total(new[] { 1 }, 1));
            """,
            "Directory.Build.props": """
                <Project>
                  <PropertyGroup><TreatWarningsAsErrors>True</TreatWarningsAsErrors></PropertyGroup>
                </Project>
            """,
            "src/Shop/Shop.csproj": """
                <Project Sdk="Microsoft.NET.Sdk">
                  <PropertyGroup>
                    <TargetFramework>net8.0</TargetFramework>
                    <ImplicitUsings>enable</ImplicitUsings>
                  </PropertyGroup>
                </Project>
            """,
            "tests/Shop.Tests/Shop.Tests.csproj": """
                <Project Sdk="Microsoft.NET.Sdk">
                  <PropertyGroup>
                    <TargetFramework>net8.0</TargetFramework>
                    <ImplicitUsings>enable</ImplicitUsings>
                  </PropertyGroup>
                  <ItemGroup>
                    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.8.0" />
                    <PackageReference Include="xunit" Version="2.6.6" />
                    <PackageReference Include="xunit.runner.visualstudio" Version="2.5.6" />
                    <ProjectReference Include="../../src/Shop/Shop.csproj" />
                  </ItemGroup>
                </Project>
            """,
            ".gitignore": "bin\nobj\n",
            "tests/Shop.Tests/CartTests.cs": """
                using Shop;
                using Xunit;

                public class CartTests
                {
                    [Fact]
                    public void Adds() => Assert.Equal(3, new Cart().Total(new[] { 1, 2 }));

                    [Fact]
                    public void Refuses() =>
                        Assert.Throws<ArgumentException>(() => new Cart().Total(new[] { -1 }));
                }
            """,
        },
        "src/Shop/Cart.cs",
        "namespace Shop;\n\npublic class Cart\n{\n}\n",
        """
            namespace Shop;

            public class Cart
            {
                private readonly List<string> _events = new(); // -

                // Only the program that no test needs calls this.
                public int Total(int[] prices, int discount)
                {
                    return Total(prices) - discount;
                }

                public int Total(int[] prices)
                {
                    _events.Add("total"); // -
                    return Sum();

                    int Sum()
                    {
                        var sum = 0;
                        foreach (var price in prices)
                        {
                            if (price < 0)
                            {
                                throw new ArgumentException("negative");
                            }
                            sum += price;
                        }
                        return sum;
                    }
                }
            }
        """,
        linux=True,
    ),
    "php": Sample(
        ["php", "composer"],
        {
            "composer.json": """
                {"require-dev": {"phpunit/phpunit": "^10 || ^11"},
                 "autoload": {"psr-4": {"Shop\\\\": "src/"}}}
            """,
            "phpunit.xml": """
                <phpunit bootstrap="vendor/autoload.php">
                  <testsuites>
                    <testsuite name="all"><directory>tests</directory></testsuite>
                  </testsuites>
                </phpunit>
            """,
            ".gitignore": "vendor\n.phpunit.cache\ncomposer.lock\n",
            "tests/CartTest.php": """
                <?php

                use PHPUnit\\Framework\\TestCase;
                use Shop\\Cart;

                class CartTest extends TestCase
                {
                    public function testAdds(): void
                    {
                        $this->assertSame(3, (new Cart())->total([1, 2]));
                    }

                    public static function files(): array
                    {
                        return [ltrim(__FILE__, '/') => [-1]];
                    }

                    /** @dataProvider files */
                    public function testRefuses(int $price): void
                    {
                        $this->expectException(RuntimeException::class);
                        (new Cart())->total([$price]);
                    }
                }
            """,
            "src/page.php": "<?php\necho (new Shop\\Cart())->format(1);\n",
        },
        "src/Cart.php",
        "<?php\n\nnamespace Shop;\n\nclass Cart\n{\n}\n",
        """
            <?php

            namespace Shop;

            class Cart
            {
                private array $events = []; // -

                public function format(int $cents): string
                {
                    return ($cents / 100) . ' EUR';
                }

                public function total(array $prices): int
                {
                    $sum = 0;
                    foreach ($prices as $price) {
                        if ($price < 0) {
                            throw new \\RuntimeException('negative');
                        }
                        $sum += $price;
                    }
                    $this->record('done'); // -
                    return $sum;
                }

                private function record(string $event): void // -
                { // -
                    $this->events[] = $event; // -
                } // -
            }
        """,
        ["composer install --quiet --no-interaction"],
        linux=True,
    ),
    "rspec": Sample(
        ["ruby", "bundle"],
        {
            "Gemfile": "source 'https://rubygems.org'\ngem 'rspec'\n",
            ".gitignore": "Gemfile.lock\n.bundle\ngems\n",
            "spec/cart_spec.rb": """
                require_relative '../lib/cart'

                RSpec.describe Cart do
                  it('adds') { expect(Cart.new.total([1, 2])).to eq(3) }
                  it('refuses') { expect { Cart.new.total([-1]) }.to raise_error(ArgumentError) }
                end
            """,
            "bin/page.rb": "require_relative '../lib/cart'\nputs Cart.new.format(1)\n",
        },
        "lib/cart.rb",
        "class Cart\nend\n",
        """
            require 'set' # -

            class Cart
              def initialize # -
                @events = Set.new # -
              end # -

              def format(cents)
                "#{cents / 100} EUR"
              end

              def total(prices)
                raise ArgumentError, 'negative' if prices.any?(&:negative?)

                record(:done) # -
                prices.sum
              end

              def record(event) # -
                @events << event # -
              end # -
            end
        """,
        ["bundle config set --local path gems", "bundle install --quiet"],
        linux=True,
    ),
    "minitest": Sample(
        ["ruby"],
        {
            "Rakefile": "",
            "spec/page_spec.rb": "raise 'there is no RSpec here'\n",
            "test/shared.rb": """
                module Shared
                  def test_refuses
                    assert_raises(ArgumentError) { Cart.new.total([-1]) }
                  end
                end
            """,
            "test/cart_test.rb": """
                require 'minitest/autorun'
                require_relative '../lib/cart'
                require_relative 'shared'

                class CartTest < Minitest::Test
                  include Shared

                  def test_adds
                    assert_equal 3, Cart.new.total([1, 2])
                  end
                end

                describe Cart do
                  it 'has nothing' do
                    _(Cart.new.total([])).must_equal 0
                  end
                end
            """,
        },
        "lib/cart.rb",
        "class Cart\nend\n",
        """
            class Cart
              LIMIT = 100 # -

              def total(prices)
                return 0 if prices.nil? # -

                raise ArgumentError, 'negative' if prices.any?(&:negative?)

                prices.sum
              rescue TypeError # -
                0 # -
              end

              def empty? # -
                true # -
              end # -
            end
        """,
    ),
    "make": Sample(
        ["make", "cc"],
        {
            "Makefile": "check:\n\t$(CC) -o cart cart.c test_cart.c && ./cart\n",
            ".gitignore": "cart\n",
            "cart.h": "int total(const int *prices, int count);\n",
            "test_cart.c": """
                #include <assert.h>
                #include "cart.h"

                int main(void) {
                  int prices[] = {1, 2};
                  assert(total(prices, 2) == 3);
                  return 0;
                }
            """,
        },
        "cart.c",
        '#include "cart.h"\n',
        """
            #include "cart.h"

            static int calls = 0; // -

            int total(const int *prices, int count) {
              if (count < 0) { // -
                return 0; // -
              } // -
              calls++; // -
              int sum = 0;
              for (int i = 0; i < count; i++) {
                sum += prices[i];
              }
              return sum;
            }
        """,
        linux=True,
    ),
}


def _without_marks(text: str) -> tuple[str, str]:
    """The code as it is, and what is left of it without the lines with a mark."""
    lines = dedent(text).lstrip("\n").split("\n")
    marks = (" // -", "  // -", " # -")
    whole, left = [], []
    for line in lines:
        mark = next((mark for mark in marks if line.endswith(mark)), None)
        whole.append(line[: -len(mark)].rstrip() if mark else line)
        if not mark:
            left.append(line)
    return "\n".join(whole), "\n".join(left)


def _squeeze(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.strip()]


@pytest.mark.parametrize("name", SAMPLES)
def test_only_the_lines_with_a_mark_go(name, project, capfd, monkeypatch):
    sample = SAMPLES[name]
    missing = any(shutil.which(program) is None for program in sample.programs)
    if missing and "ZAVORRA_ALL" not in os.environ:
        pytest.skip(f"needs {' and '.join(sample.programs)}")
    if sample.linux and sys.platform != "linux":
        pytest.skip("it takes long, and Linux tries it")
    for path, text in sample.files.items():
        project.write(path, text)
    project.write(sample.code, sample.before)
    for command in sample.setup:
        done = subprocess.run(command, shell=True, cwd=project.root, capture_output=True, text=True)
        if done.returncode:
            if os.environ.get("CI"):
                raise AssertionError(done.stdout + done.stderr)
            pytest.skip(f"this does not work here: {command}")
    project.commit()
    whole, left = _without_marks(sample.after)
    project.write(sample.code, whole)

    arguments = ["--test", "make check"] if name == "make" else []
    temporary = Path(tempfile.mkdtemp())  # with a short name, since sockets go there
    fast: list[bool] = []
    with monkeypatch.context() as patch:
        for tool in (Maven, DotNet):  # whether the tries did without them

            def agrees(self, *args, old=tool.agrees):
                fast.append(old(self, *args))
                return fast[-1]

            patch.setattr(tool, "agrees", agrees)
        patch.setenv("TMPDIR", str(temporary))
        patch.setattr(tempfile, "tempdir", str(temporary))
        assert main(["--apply", "--json", *arguments]) == 0
    assert [str(path) for path in temporary.rglob("*")][-9:] == []
    temporary.rmdir()
    assert not Path(f"/tmp/zavorra{os.getpid()}").exists()  # the socket of the C# compiler
    out, err = capfd.readouterr()
    result = json.loads(out)
    assert "could not tell which lines" not in err
    assert fast == [True] * (name in {"java", "csharp"})

    assert _squeeze(project.read(sample.code)) == _squeeze(left)
    assert result["complete"]
    assert main(["--undo"]) == 0
    assert project.read(sample.code) == whole


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_package_whose_tests_do_not_run_is_not_judged(project, capfd):
    for path, text in PACKAGES.items():
        project.write(path, text)
    code = "packages/cart/src/cart.js"
    project.write(code, OLD_JS)
    project.commit()
    project.write(code, _without_marks(CART_JS)[0])

    assert main([]) == 2
    told = capfd.readouterr().err
    assert "node finds no test in packages/cart" in told
    assert f"no test runs anything in the changed files: {code}" in told
