import ast

from app.adapters.python.analyzer import SourceUnit, analyze_unit
from app.adapters.python.extract import apply_replacements, extract, free_names
from app.analyzers.secrets import scan_text


def _unit(source: str) -> SourceUnit:
    unit = SourceUnit("s.py", "script", source)
    analyze_unit(unit)
    return unit


def test_keeps_pure_functions_and_drops_side_effects():
    unit = _unit("import math\nX = 2\ndef f(a):\n    return math.sqrt(a) * X\nprint(f(4))\n")
    result = extract(unit, [])
    assert result.kept == ["f"]
    assert "print(" not in result.module_text
    assert result.side_effect_statements == 1


def test_functions_depending_on_runtime_state_are_dropped_with_reason():
    unit = _unit(
        "import json\nMODEL = json.loads('{}')\ndef predict(x):\n    return MODEL\n"
        "def helper(y):\n    return predict(y)\n"
    )
    result = extract(unit, [])
    assert result.kept == []
    assert "MODEL" in result.dropped_functions["predict"]
    assert "helper" in result.dropped_functions


def test_paths_and_secrets_move_to_settings():
    key = "sk-" + "proj-" + "A" * 10 + "b9C8d7E6f5G4h3"
    source = f'PATH = "C:/Users/me/data.csv"\nKEY = "{key}"\ndef f():\n    return PATH, KEY\n'
    result = extract(_unit(source), scan_text(source, "s.py"))
    assert 'str(settings.data_dir / "data.csv")' in result.module_text
    assert "settings.openai_api_key" in result.module_text
    assert key not in result.module_text
    assert key in result.original_text  # the golden harness runs the untouched code
    assert result.settings_fields == {"data_dir": "path", "openai_api_key": "secret"}


def test_notebook_redefinitions_keep_the_last_one():
    unit = _unit("def f():\n    return 1\nf()\ndef f():\n    return 2\n")
    result = extract(unit, [])
    assert result.module_text.count("def f") == 1 and "return 2" in result.module_text


def test_replacements_use_utf8_byte_offsets():
    text = 'x = "héllo"; y = "/home/a"\n'
    node = [n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant)][1]
    out = apply_replacements(text, [(1, node.col_offset, 1, node.end_col_offset, "P")])
    assert out == 'x = "héllo"; y = P\n'


def test_free_names_respect_params_locals_and_comprehensions():
    fn = ast.parse(
        "def f(a, *args, k=1):\n    b = a + k\n    return [b + i for i in args] + [G]\n"
    ).body[0]
    assert free_names(fn) == {"G"}
