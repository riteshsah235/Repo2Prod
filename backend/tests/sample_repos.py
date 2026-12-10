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


def make_rust_repo(root: Path) -> Path:
    """A language without an adapter yet: gets a readiness report."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "Cargo.toml").write_text('[package]\nname = "cli"\nversion = "0.1.0"\n')
    (root / "src" / "main.rs").write_text(
        f'const TOKEN: &str = "{FAKE_OPENAI_KEY}";\nfn main() {{ println!("{{}}", TOKEN.len()); }}\n'
    )
    _commit(root)
    return root


def _commit(root: Path) -> None:
    env_args = ["-c", "user.email=test@example.com", "-c", "user.name=Test"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", *env_args, "commit", "-q", "-m", "init"], cwd=root, check=True)
