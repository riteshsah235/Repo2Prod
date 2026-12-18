"""Builders for small, deliberately messy repositories used across the test suite.

Secrets are assembled at runtime so no key-shaped string is ever committed to this repo.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

FAKE_OPENAI_KEY = "sk-" + "proj-" + "Zq8vT3kLm2Xw9RbN4yHc7PdE1sJf6GaU"

APP_PY = '''import os
import json
import math

DATA_PATH = "C:/Users/admin/Desktop/hackathon/data.csv"
API_KEY = "{key}"
THRESHOLD = 0.5
from utils import normalise


def add(a: int, b: int) -> int:
    return a + b


def clean_text(text: str) -> str:
    """Lower-case and strip punctuation."""
    l = text.lower()
    return "".join(ch for ch in l if ch.isalnum() or ch == " ").strip()


def score(values: list[float], weight: float = 2.0) -> float:
    total = sum(v * weight for v in values)
    return round(math.sqrt(abs(total)), 4)


def classify(x: float) -> str:
    return "positive" if normalise(x) > THRESHOLD else "negative"


def data_file():
    return DATA_PATH


MODEL = json.loads('{{"bias": 1}}')


def predict(x: float) -> float:
    return x + MODEL["bias"]


print("training...")
results = [add(i, i) for i in range(3)]
print(results)

if __name__ == "__main__":
    print(clean_text("Hello, World!"))
'''

UTILS_PY = """def normalise(x):
    return max(0.0, min(1.0, x))
"""


def _notebook() -> dict:
    cells = [
        ["%matplotlib inline\n", "import statistics\n", "!pip install nothing\n"],
        ["def mean_of(numbers: list[float]) -> float:\n", "    return statistics.mean(numbers)\n"],
        ["data = [1, 2, 3]\n", "mean_of(data)\n"],
        ["def greet(name: str = 'world') -> str:\n", "    return f'Hello, {name}!'\n"],
    ]
    return {
        "cells": [
            {
                "cell_type": "code",
                "metadata": {},
                "source": c,
                "outputs": [],
                "execution_count": None,
            }
            for c in cells
        ]
        + [{"cell_type": "markdown", "metadata": {}, "source": ["# Notes"]}],
        "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def make_messy_repo(root: Path, *, git: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text(APP_PY.format(key=FAKE_OPENAI_KEY))
    (root / "utils.py").write_text(UTILS_PY)
    (root / "analysis.ipynb").write_text(json.dumps(_notebook(), indent=1))
    (root / "README.md").write_text("# hackathon project\n")
    if git:
        _commit(root)
    return root


FAKE_STRIPE_KEY = "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc9X"

PRICING_TS = """// Pricing helpers for the hackathon shop.
import { roundTo } from './round'

/** Price after a percentage discount, rounded to cents. */
export function applyDiscount(price: number, percent: number): number {
  return roundTo(price * (1 - percent / 100), 2)
}

/** Format an amount with a currency code. */
export function formatPrice(amount: number, currency: string = 'USD'): string {
  return `${currency} ${amount.toFixed(2)}`
}

export const slugify = (title: string): string =>
  title.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '')

/** Median of a list of prices. */
export function median(prices: number[]): number {
  if (prices.length === 0) throw new Error('no prices')
  const sorted = [...prices].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

export async function fetchRates(): Promise<Record<string, number>> {
  const res = await fetch('https://example.com/rates')
  return res.json()
}
"""

ROUND_TS = """export function roundTo(value: number, digits: number): number {
  const f = 10 ** digits
  return Math.round(value * f) / f
}
"""


def make_ts_repo(root: Path) -> Path:
    """A TypeScript library: typed functions, an extensionless import and a live Stripe key."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "pricing.ts").write_text(PRICING_TS)
    (root / "src" / "round.ts").write_text(ROUND_TS)
    (root / "src" / "config.ts").write_text(
        f'export const STRIPE_KEY = "{FAKE_STRIPE_KEY}"\nexport const CURRENCY = "USD"\n'
    )
    (root / "package.json").write_text(
        json.dumps({"name": "shop-pricing", "version": "0.1.0", "type": "module"}, indent=2)
    )
    (root / "tsconfig.json").write_text('{"compilerOptions": {"strict": true}}\n')
    _commit(root)
    return root


NOTES_LIB_JS = """// Text helpers used by the notes API.
function wordCount(text) {
  return text.split(/\\s+/).filter(Boolean).length
}

/**
 * First sentence of a note, at most `limit` characters.
 * @param {string} text
 * @param {number} limit
 */
function summarize(text, limit) {
  const first = text.split('.')[0]
  return first.length > limit ? first.slice(0, limit) + '...' : first
}

function tags(text) {
  return [...new Set(text.toLowerCase().match(/#[a-z0-9]+/g) || [])]
}

module.exports = { wordCount, summarize, tags }
"""

NOTES_SERVER_JS = """const http = require('http')
const { wordCount, summarize } = require('./lib/notes')

const OPENAI_API_KEY = "__KEY__"
const notes = []

const server = http.createServer((req, res) => {
  if (req.url === '/health') {
    res.writeHead(200, { 'content-type': 'application/json' })
    return res.end(JSON.stringify({ status: 'ok' }))
  }
  if (req.url === '/notes' && req.method === 'GET') {
    res.writeHead(200, { 'content-type': 'application/json' })
    return res.end(JSON.stringify(notes.map((n) => ({ ...n, words: wordCount(n.text), summary: summarize(n.text, 40) }))))
  }
  res.writeHead(404)
  res.end()
})

server.listen(3000, () => console.log('notes api on 3000', Boolean(OPENAI_API_KEY)))
"""


def make_node_service_repo(root: Path) -> Path:
    """An existing Node.js HTTP server (CommonJS) with a hardcoded port and an API key."""
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "lib" / "notes.js").write_text(NOTES_LIB_JS)
    (root / "index.js").write_text(NOTES_SERVER_JS.replace("__KEY__", FAKE_OPENAI_KEY))
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": "notes-api",
                "version": "1.0.0",
                "main": "index.js",
                "scripts": {"start": "node index.js"},
            },
            indent=2,
        )
    )
    _commit(root)
    return root


TEXTKIT_GO = """package textkit

import (
\t"errors"
\t"strings"
)

// WordCount counts whitespace-separated words.
func WordCount(text string) int {
\treturn len(strings.Fields(text))
}

// Slug turns a title into a URL slug.
func Slug(title string) string {
\treturn strings.Trim(strings.Join(strings.FieldsFunc(strings.ToLower(title), func(r rune) bool {
\t\treturn !(r >= 'a' && r <= 'z' || r >= '0' && r <= '9')
\t}), "-"), "-")
}

// Mean is the average of the values; empty input is an error.
func Mean(values []float64) (float64, error) {
\tif len(values) == 0 {
\t\treturn 0, errors.New("no values")
\t}
\ttotal := 0.0
\tfor _, v := range values {
\t\ttotal += v
\t}
\treturn total / float64(len(values)), nil
}

// Clamp keeps n between lo and hi.
func Clamp(n, lo, hi int) int {
\tif n < lo {
\t\treturn lo
\t}
\tif n > hi {
\t\treturn hi
\t}
\treturn n
}

func helper() {}
"""

CLIENT_GO = """package textkit

const apiKey = "__KEY__"

// Authorized reports whether an API key is configured.
func Authorized() bool {
\treturn apiKey != ""
}
"""

MAIN_GO = """package main

import (
\t"fmt"
\t"os"
\t"strings"

\t"example.com/textkit/textkit"
)

func main() {
\tfmt.Println(textkit.WordCount(strings.Join(os.Args[1:], " ")))
}
"""


def make_go_repo(root: Path) -> Path:
    """A Go module: a library package with a committed key, plus a small CLI."""
    (root / "textkit").mkdir(parents=True, exist_ok=True)
    (root / "go.mod").write_text("module example.com/textkit\n\ngo 1.22\n")
    (root / "textkit" / "textkit.go").write_text(TEXTKIT_GO)
    (root / "textkit" / "client.go").write_text(CLIENT_GO.replace("__KEY__", FAKE_OPENAI_KEY))
    (root / "main.go").write_text(MAIN_GO)
    _commit(root)
    return root


GEOMETRY_JAVA = """package com.example.geometry;

/** Geometry helpers from the hackathon. */
public class Geometry {
    private static final String API_KEY = "__KEY__";

    /** Area of a rectangle. */
    public static double area(double width, double height) {
        return width * height;
    }

    public static int clamp(int value, int low, int high) {
        return Math.max(low, Math.min(high, value));
    }

    public static int[] scale(int[] values, int factor) {
        int[] out = new int[values.length];
        for (int i = 0; i < values.length; i++) {
            out[i] = values[i] * factor;
        }
        return out;
    }

    public static boolean hasKey() {
        return !API_KEY.isEmpty();
    }

    public static void main(String[] args) {
        System.out.println(area(3, 4));
    }
}
"""

STRINGS_JAVA = """package com.example.geometry;

import java.util.ArrayList;
import java.util.List;

public class StringTools {
    public static String shout(String text) {
        if (text.isEmpty()) {
            throw new IllegalArgumentException("empty text");
        }
        return text.toUpperCase() + "!";
    }

    public static List<String> words(String text) {
        List<String> out = new ArrayList<>();
        for (String w : text.split("\\\\s+")) {
            if (!w.isEmpty()) {
                out.add(w);
            }
        }
        return out;
    }

    public static String pad(String text, int width) {
        return String.format("%-" + width + "s|", text);
    }

    public static String pad(String text) {
        return pad(text, 10);
    }
}
"""


def make_java_repo(root: Path) -> Path:
    """Plain Java sources with no build tool, a committed key and an overloaded method."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Geometry.java").write_text(GEOMETRY_JAVA.replace("__KEY__", FAKE_OPENAI_KEY))
    (root / "StringTools.java").write_text(STRINGS_JAVA)
    _commit(root)
    return root


FORMAT_TS = """export function initials(name: string): string {
  return name.split(' ').map((part) => part[0]?.toUpperCase() ?? '').join('')
}

export function percent(ratio: number): string {
  return `${Math.round(ratio * 100)}%`
}
"""

SCORE_PY = """def risk_score(age: int, income: float) -> float:
    \"\"\"A toy credit score between 0 and 1.\"\"\"
    return round(min(1.0, age / 100 + 50_000 / max(income, 1.0) / 10), 4)


def label(score: float) -> str:
    return "high" if score > 0.5 else "low"
"""


def make_mixed_repo(root: Path) -> Path:
    """A Python model service in api/ next to a TypeScript package in web/."""
    (root / "api").mkdir(parents=True, exist_ok=True)
    (root / "web" / "src").mkdir(parents=True, exist_ok=True)
    (root / "api" / "score.py").write_text(SCORE_PY)
    (root / "api" / "requirements.txt").write_text("")
    (root / "web" / "src" / "format.ts").write_text(FORMAT_TS)
    (root / "web" / "package.json").write_text('{"name": "web", "version": "1.0.0"}\n')
    (root / "README.md").write_text("# mixed stack\n")
    _commit(root)
    return root


STATS_RS = """//! Statistics helpers from the hackathon.

const API_KEY: &str = "__KEY__";

/// Arithmetic mean of the values (0 for an empty list).
pub fn mean(values: &[f64]) -> f64 {
    if values.is_empty() {
        return 0.0;
    }
    values.iter().sum::<f64>() / values.len() as f64
}

pub fn clamp(value: i64, low: i64, high: i64) -> i64 {
    value.max(low).min(high)
}

pub fn shout(text: &str) -> String {
    format!("{}!", text.to_uppercase())
}

pub fn parse_score(text: String) -> Result<u32, String> {
    text.trim().parse::<u32>().map_err(|e| e.to_string())
}

pub fn has_key() -> bool {
    !API_KEY.is_empty()
}

pub fn first_word(sentence: &str) -> Option<String> {
    sentence.split_whitespace().next().map(|w| w.to_string())
}

pub mod text;
"""

TEXT_RS = """/// Words longer than `limit` characters.
pub fn long_words(text: &str, limit: usize) -> Vec<String> {
    text.split_whitespace()
        .filter(|w| w.len() > limit)
        .map(String::from)
        .collect()
}

pub fn label<T: std::fmt::Display>(value: T) -> String {
    format!("<{}>", value)
}
"""


def make_rust_repo(root: Path) -> Path:
    """A Rust library crate: public functions, a module, a committed key, a CLI."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "Cargo.toml").write_text(
        '[package]\nname = "stats-kit"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\n'
    )
    (root / "src" / "lib.rs").write_text(STATS_RS.replace("__KEY__", FAKE_OPENAI_KEY))
    (root / "src" / "text.rs").write_text(TEXT_RS)
    (root / "src" / "main.rs").write_text(
        'fn main() {\n    println!("{}", stats_kit::mean(&[1.0, 2.0, 3.0]));\n}\n'
    )
    _commit(root)
    return root


RUST_SERVER = """use std::io::{Read, Write};
use std::net::TcpListener;

fn main() {
    let listener = TcpListener::bind("127.0.0.1:7878").unwrap();
    for stream in listener.incoming() {
        let mut stream = stream.unwrap();
        let mut buf = [0; 1024];
        let _ = stream.read(&mut buf);
        let body = "hello";
        let _ = write!(
            stream,
            "HTTP/1.1 200 OK\\r\\nContent-Length: {}\\r\\n\\r\\n{}",
            body.len(),
            body
        );
    }
}
"""


def make_rust_server_repo(root: Path) -> Path:
    """A Rust binary that already serves HTTP on a hardcoded port."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "Cargo.toml").write_text(
        '[package]\nname = "hello-server"\nversion = "0.1.0"\nedition = "2021"\n'
    )
    (root / "src" / "main.rs").write_text(RUST_SERVER)
    _commit(root)
    return root


PRICING_RB = """# Pricing helpers.
API_TOKEN = "__KEY__"

# @param price [Float]
# @param percent [Integer]
def discount(price, percent)
  (price * (100 - percent) / 100.0).round(2)
end

def slugify(text)
  text.downcase.strip.gsub(/[^a-z0-9]+/, "-")
end

def divide(a, b)
  a / b
end

module Cart
  # @param prices [Array<Float>]
  def self.total(prices)
    prices.sum.round(2)
  end
end

if __FILE__ == $PROGRAM_NAME
  puts discount(10.0, 15)
end
"""


def make_ruby_repo(root: Path) -> Path:
    """Plain Ruby library code with YARD types and a committed token."""
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "lib" / "pricing.rb").write_text(PRICING_RB.replace("__KEY__", FAKE_STRIPE_KEY))
    (root / "README.md").write_text("# pricing\n")
    _commit(root)
    return root


GEO_PHP = """<?php
// Geometry helpers.
const MAPS_KEY = '__KEY__';

function area(float $width, float $height): float {
    return $width * $height;
}

/**
 * @param int[] $values
 */
function scale(array $values, int $factor): array {
    return array_map(fn ($v) => $v * $factor, $values);
}

function greet(string $name): string {
    return "Hello, $name!";
}

function ratio(int $a, int $b): float {
    if ($b === 0) {
        throw new InvalidArgumentException('b must not be zero');
    }
    return $a / $b;
}

function log_visit(string $page): void {
    error_log($page);
}
"""


def make_php_repo(root: Path) -> Path:
    """Typed PHP functions plus a committed key."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "geometry.php").write_text(GEO_PHP.replace("__KEY__", FAKE_OPENAI_KEY))
    _commit(root)
    return root


def make_php_site_repo(root: Path) -> Path:
    """A plain PHP web page (service mode)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.php").write_text(
        "<?php $name = htmlspecialchars($_GET['name'] ?? 'world'); ?>\n"
        "<!doctype html><html><body><h1>Hello, <?= $name ?></h1></body></html>\n"
    )
    _commit(root)
    return root


CALC_C = """#include <stdio.h>
#include <stdlib.h>

int add(int a, int b) { return a + b; }

int main(int argc, char **argv) {
    int a = argc > 1 ? atoi(argv[1]) : 2;
    printf("%d\\n", add(a, 3));
    return 0;
}
"""

CMAKE_CPP = """cmake_minimum_required(VERSION 3.16)
project(wordcount LANGUAGES CXX)
add_executable(wordcount src/main.cpp)
enable_testing()
add_executable(wordcount_test tests/wordcount_test.cpp)
add_test(NAME wordcount_test COMMAND wordcount_test)
"""


def make_c_repo(root: Path) -> Path:
    """Plain C sources without a build system: gets a generated CMakeLists.txt."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "calc.c").write_text(CALC_C)
    _commit(root)
    return root


def make_cpp_repo(root: Path) -> Path:
    """A CMake C++ project with a ctest test."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "CMakeLists.txt").write_text(CMAKE_CPP)
    (root / "src" / "main.cpp").write_text(
        '#include <iostream>\nint main() { std::cout << "words" << std::endl; return 0; }\n'
    )
    (root / "tests" / "wordcount_test.cpp").write_text(
        "#include <cassert>\nint main() { assert(1 + 1 == 2); return 0; }\n"
    )
    _commit(root)
    return root


def make_static_site_repo(root: Path) -> Path:
    """A static website: HTML, CSS and one image."""
    (root / "css").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="css/site.css"></head>'
        '<body><a href="about.html">About</a></body></html>\n'
    )
    (root / "about.html").write_text("<!doctype html><html><body>About us</body></html>\n")
    (root / "css" / "site.css").write_text("body { font-family: sans-serif; }\n")
    _commit(root)
    return root


def make_csharp_repo(root: Path) -> Path:
    """An ASP.NET Core minimal API (built and tested in CI when no .NET SDK is present)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "TodoApi.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk.Web">\n  <PropertyGroup>\n'
        "    <TargetFramework>net8.0</TargetFramework>\n"
        "    <ImplicitUsings>enable</ImplicitUsings>\n  </PropertyGroup>\n</Project>\n"
    )
    (root / "Program.cs").write_text(
        "var builder = WebApplication.CreateBuilder(args);\nvar app = builder.Build();\n"
        'app.MapGet("/", () => "ok");\napp.Run("http://localhost:5000");\n'
    )
    _commit(root)
    return root


def make_haskell_repo(root: Path) -> Path:
    """A language with no adapter: starter Dockerfile, CI and a readiness report."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Main.hs").write_text(f'main = putStrLn "{FAKE_OPENAI_KEY}"\n')
    (root / "app.cabal").write_text("name: app\nversion: 0.1.0\n")
    _commit(root)
    return root


KOTLIN_BUILD = """plugins {
    kotlin("jvm") version "2.1.0"
    application
}

repositories { mavenCentral() }

dependencies { testImplementation(kotlin("test")) }

kotlin { jvmToolchain(21) }

application { mainClass.set("MainKt") }

tasks.test { useJUnitPlatform() }
"""


def make_kotlin_repo(root: Path) -> Path:
    """A Kotlin command-line app built with Gradle (application plugin) and one test."""
    (root / "src" / "main" / "kotlin").mkdir(parents=True, exist_ok=True)
    (root / "src" / "test" / "kotlin").mkdir(parents=True, exist_ok=True)
    (root / "settings.gradle.kts").write_text('rootProject.name = "greeter"\n')
    (root / "build.gradle.kts").write_text(KOTLIN_BUILD)
    (root / "src" / "main" / "kotlin" / "Main.kt").write_text(
        'fun greet(name: String) = "Hello, $name"\n\nfun main() = println(greet("world"))\n'
    )
    (root / "src" / "test" / "kotlin" / "MainTest.kt").write_text(
        "import kotlin.test.Test\nimport kotlin.test.assertEquals\n\n"
        'class MainTest {\n    @Test\n    fun greets() = assertEquals("Hello, a", greet("a"))\n}\n'
    )
    _commit(root)
    return root


def make_docker_repo(root: Path) -> Path:
    """A language Repo2Prod has no adapter for, but with its own Dockerfile."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "server.lua").write_text('print("hello")\n')
    (root / "Dockerfile").write_text(
        'FROM alpine:3\nCOPY server.lua /srv/\nCMD ["cat", "/srv/server.lua"]\n'
    )
    _commit(root)
    return root


def make_polyglot_repo(root: Path) -> Path:
    """Rust core/ + Ruby web/ + PHP admin/ in one repo."""
    make_rust_repo(root / "core")
    make_ruby_repo(root / "web")
    make_php_repo(root / "admin")
    (root / "web" / "Gemfile").write_text('source "https://rubygems.org"\n')
    (root / "admin" / "composer.json").write_text('{"name": "demo/admin"}\n')
    for sub in ("core", "web", "admin"):
        subprocess.run(["rm", "-rf", str(root / sub / ".git")], check=True)
    _commit(root)
    return root


BROWSER_SCRIPT_JS = """// Tip calculator page script (a classic <script>, no modules).
const form = document.getElementById('tip-form')
const output = document.querySelector('#result')

function tipAmount(bill, percent) {
  return Math.round(bill * percent) / 100
}

const splitBill = (total, people) => {
  if (people < 1) throw new Error('at least one person')
  return { each: Math.round((total / people) * 100) / 100, people }
}

function render(bill, percent) {
  output.textContent = String(tipAmount(bill, percent))
}

form.addEventListener('submit', (event) => {
  event.preventDefault()
  render(Number(form.bill.value), Number(form.percent.value))
})
localStorage.setItem('visited', 'yes')
"""

BROWSER_MODULE_MJS = """// Page module: touches the page as soon as it loads.
const app = document.querySelector('#app')

export function formatPrice(cents) {
  return '$' + (cents / 100).toFixed(2)
}

app.textContent = formatPrice(1999)
window.addEventListener('resize', () => {})
"""


def make_browser_repo(root: Path) -> Path:
    """A static web page whose scripts use document/window at load time."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text(
        "<!doctype html><title>Tips</title><form id=tip-form></form><p id=result></p>"
        '<div id=app></div><script src="script.js"></script>'
        '<script type="module" src="ui.mjs"></script>\n'
    )
    (root / "script.js").write_text(BROWSER_SCRIPT_JS)
    (root / "ui.mjs").write_text(BROWSER_MODULE_MJS)
    (root / "package.json").write_text(
        json.dumps({"name": "tips", "version": "1.0.0", "private": True}, indent=2)
    )
    _commit(root)
    return root


def make_csharp_lib_repo(root: Path) -> Path:
    """A C# library with an xUnit test project (net8.0, runs on a newer SDK)."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "src" / "Calc.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
        "    <TargetFramework>net8.0</TargetFramework>\n  </PropertyGroup>\n</Project>\n"
    )
    (root / "src" / "Calc.cs").write_text(
        "namespace Calc;\npublic static class Ops\n{\n"
        "    public static int Add(int a, int b) => a + b;\n}\n"
    )
    (root / "tests" / "Calc.Tests.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
        "    <TargetFramework>net8.0</TargetFramework>\n    <IsPackable>false</IsPackable>\n"
        "  </PropertyGroup>\n  <ItemGroup>\n"
        '    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.12.0" />\n'
        '    <PackageReference Include="xunit" Version="2.9.2" />\n'
        '    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2" />\n'
        '  </ItemGroup>\n  <ItemGroup>\n    <ProjectReference Include="../src/Calc.csproj" />\n'
        "  </ItemGroup>\n</Project>\n"
    )
    (root / "tests" / "OpsTests.cs").write_text(
        "using Xunit;\nnamespace Calc.Tests;\npublic class OpsTests\n{\n"
        "    [Fact]\n    public void Adds() => Assert.Equal(5, Calc.Ops.Add(2, 3));\n}\n"
    )
    _commit(root)
    return root


def make_dart_repo(root: Path) -> Path:
    """A Dart package with a command-line entry point and a test."""
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "bin").mkdir(parents=True, exist_ok=True)
    (root / "test").mkdir(parents=True, exist_ok=True)
    (root / "pubspec.yaml").write_text(
        "name: greeter\nversion: 1.0.0\nenvironment:\n  sdk: ^3.0.0\n"
        "dev_dependencies:\n  test: ^1.24.0\n"
    )
    (root / "lib" / "greeter.dart").write_text("String greet(String name) => 'Hello, $name';\n")
    (root / "bin" / "greeter.dart").write_text(
        "import 'package:greeter/greeter.dart';\n\nvoid main() => print(greet('world'));\n"
    )
    (root / "test" / "greeter_test.dart").write_text(
        "import 'package:greeter/greeter.dart';\nimport 'package:test/test.dart';\n\n"
        "void main() {\n  test('greets', () => expect(greet('a'), 'Hello, a'));\n}\n"
    )
    _commit(root)
    return root


def make_elixir_repo(root: Path) -> Path:
    """A Mix project with one ExUnit test and no dependencies."""
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "test").mkdir(parents=True, exist_ok=True)
    (root / "mix.exs").write_text(
        "defmodule Greeter.MixProject do\n  use Mix.Project\n\n"
        '  def project, do: [app: :greeter, version: "0.1.0", elixir: "~> 1.14", deps: []]\n'
        "end\n"
    )
    (root / "lib" / "greeter.ex").write_text(
        'defmodule Greeter do\n  def greet(name), do: "Hello, #{name}"\nend\n'
    )
    (root / "test" / "test_helper.exs").write_text("ExUnit.start()\n")
    (root / "test" / "greeter_test.exs").write_text(
        "defmodule GreeterTest do\n  use ExUnit.Case\n"
        '  test "greets", do: assert(Greeter.greet("a") == "Hello, a")\nend\n'
    )
    _commit(root)
    return root


def make_scala_repo(root: Path) -> Path:
    """An sbt project with a main object and a munit test."""
    (root / "project").mkdir(parents=True, exist_ok=True)
    (root / "src" / "main" / "scala").mkdir(parents=True, exist_ok=True)
    (root / "src" / "test" / "scala").mkdir(parents=True, exist_ok=True)
    (root / "project" / "build.properties").write_text("sbt.version=1.11.7\n")
    (root / "build.sbt").write_text(
        'scalaVersion := "3.3.4"\nname := "greeter"\n'
        'libraryDependencies += "org.scalameta" %% "munit" % "1.0.2" % Test\n'
    )
    (root / "src" / "main" / "scala" / "Main.scala").write_text(
        'def greet(name: String): String = s"Hello, $name"\n\n'
        '@main def run(): Unit = println(greet("world"))\n'
    )
    (root / "src" / "test" / "scala" / "MainSuite.scala").write_text(
        'class MainSuite extends munit.FunSuite:\n  test("greets") {\n'
        '    assertEquals(greet("a"), "Hello, a")\n  }\n'
    )
    _commit(root)
    return root


def _commit(root: Path) -> None:
    env_args = ["-c", "user.email=test@example.com", "-c", "user.name=Test"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", *env_args, "commit", "-q", "-m", "init"], cwd=root, check=True)
