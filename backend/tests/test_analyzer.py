import json

from app.adapters.python.analyzer import (
    SourceUnit,
    analyze_unit,
    discover,
    notebook_to_source,
    third_party_requirements,
)
from app.adapters.python.pypi_map import to_distribution
from tests.sample_repos import make_messy_repo


def test_notebook_magics_are_commented_out():
    nb = {
        "cells": [
            {"cell_type": "code", "source": ["%pip install x\n", "!ls\n", "x = 1\n"]},
            {"cell_type": "markdown", "source": "# hi"},
        ]
    }
    src = notebook_to_source(json.dumps(nb))
    assert "# %pip install x" in src and "# !ls" in src and "x = 1" in src
    assert "# hi" not in src


def test_detects_hardcoded_paths_but_not_docstrings():
    unit = SourceUnit(
        "a.py", "script", '"""/home/me/doc"""\nP = "/home/me/data.csv"\nQ = "rel/x.csv"\n'
    )
    analyze_unit(unit)
    assert [p.value for p in unit.hardcoded_paths] == ["/home/me/data.csv"]


def test_python2_code_is_rejected():
    unit = SourceUnit("old.py", "script", 'print "hello"\n')
    analyze_unit(unit)
    assert unit.tree is None and unit.error


def test_discover_classifies_scripts_libraries_and_notebooks(tmp_path):
    make_messy_repo(tmp_path, git=False)
    units = {u.rel_path: u for u in discover(tmp_path)}
    assert units["app.py"].is_extractable
    assert units["analysis.ipynb"].kind == "notebook" and units["analysis.ipynb"].is_extractable
    assert units["utils.py"].imported_by_repo and not units["utils.py"].is_extractable
    assert units["app.py"].has_main_guard


def test_requirements_map_import_names_to_pypi(tmp_path):
    (tmp_path / "m.py").write_text(
        "import cv2\nimport numpy as np\nfrom sklearn import svm\nimport os\n"
    )
    assert third_party_requirements(discover(tmp_path)) == [
        "numpy",
        "opencv-python-headless",
        "scikit-learn",
    ]


def test_pypi_map_edge_cases():
    assert to_distribution("PIL.Image") == "Pillow"
    assert to_distribution("IPython.display") is None
    assert to_distribution("google.colab") is None
    assert to_distribution("requests") == "requests"
