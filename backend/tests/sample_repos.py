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


def make_js_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.js").write_text("const express = require('express');\n")
    (root / "package.json").write_text('{"name": "demo", "version": "1.0.0"}\n')
    _commit(root)
    return root


def _commit(root: Path) -> None:
    env_args = ["-c", "user.email=test@example.com", "-c", "user.name=Test"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", *env_args, "commit", "-q", "-m", "init"], cwd=root, check=True)
