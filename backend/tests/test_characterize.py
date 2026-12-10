from app.adapters.python.analyzer import FunctionInfo, Param
from app.adapters.python.characterize import exposable, normalise_type, sample_cases


def fn(*params, name="f", is_async=False):
    return FunctionInfo(name, list(params), None, 1, "", is_async, False)


def test_normalise_type():
    assert normalise_type("int") == "int"
    assert normalise_type("Optional[str]") == "str | None"
    assert normalise_type("List[float]") == "list[float]"
    assert normalise_type("Dict[str, int]") == "dict[str, int]"
    assert normalise_type("pd.DataFrame") is None
    assert normalise_type(None) == "Any"


def test_exposable_rules():
    ok, _, fields = exposable(fn(Param("a", "int", False), Param("w", "float", True, 2.0, True)))
    assert ok and fields == [("a", "int", None), ("w", "float", "2.0")]
    assert not exposable(fn(name="_private"))[0]
    assert not exposable(fn(is_async=True))[0]
    assert not exposable(fn(Param("df", "pd.DataFrame", False)))[0]
    assert not exposable(fn(Param("json", "str", False)))[0]


def test_sample_cases_from_types_and_names():
    assert sample_cases(fn(Param("a", "int", False), Param("text", None, False))) == [
        {"a": 3, "text": "hello world"},
        {"a": 7, "text": "Repo2Prod"},
    ]
    assert sample_cases(fn(Param("mystery", None, False))) == []
    assert sample_cases(fn(Param("n", "int", True, 5, True))) == [{}]
