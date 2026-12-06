import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "check_links", Path(__file__).resolve().parents[1] / "tools" / "check_links.py"
)
check_links = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_links)


def test_extracts_inline_auto_and_bare_links():
    md = "[a](https://a.example/x). <https://b.example> see https://c.example/y)."
    assert check_links.extract_links(md) == [
        "https://a.example/x",
        "https://b.example",
        "https://c.example/y",
    ]


def test_ignores_relative_and_mailto():
    assert check_links.extract_links("[x](../ch01.md) [m](mailto:a@b.example)") == []


def test_deduplicates():
    md = "[a](https://a.example/x) and again https://a.example/x"
    assert check_links.extract_links(md) == ["https://a.example/x"]
