import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "check_links", Path(__file__).resolve().parents[1] / "tools" / "check_links.py"
)
check_links = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_links)


def test_extracts_inline_auto_and_bare_links():
    md = "[a](https://a.org/x). <https://b.org> see https://c.org/y)."
    assert check_links.extract_links(md) == [
        "https://a.org/x",
        "https://b.org",
        "https://c.org/y",
    ]


def test_ignores_relative_and_mailto():
    assert check_links.extract_links("[x](../ch01.md) [m](mailto:a@b.org)") == []


def test_deduplicates():
    md = "[a](https://a.org/x) and again https://a.org/x"
    assert check_links.extract_links(md) == ["https://a.org/x"]


def test_ignores_local_and_example_hosts():
    md = "http://localhost:11434/v1 http://127.0.0.1:9/v1 https://shop.example/x https://real.org/"
    assert check_links.extract_links(md) == ["https://real.org/"]


def test_code_templates_are_not_links():
    text = 'found += [f"{d} in https://{spec[\'host\']} link"] and see https://example.org/x'
    assert check_links.extract_links(text) == ["https://example.org/x"]


def test_listen_address_is_not_a_link():
    from tools.check_links import extract_links

    assert extract_links("INFO: Uvicorn running on http://0.0.0.0:8080 (Press CTRL+C to quit)") == []


def test_the_books_own_torn_down_service_is_not_checked():
    # Chapter 30 tears the service down; its address stays in the recorded outputs as evidence.
    from tools.check_links import extract_links

    text = ("smoke: 5/5 passed at https://kestrel-7dbmlmlfha-uc.a.run.app and https://canary---kestrel-7dbmlmlfha-uc.a.run.app "
            "see https://cloud.google.com/run/docs and https://someone-else-xyz-uc.a.run.app")
    assert extract_links(text) == ["https://cloud.google.com/run/docs", "https://someone-else-xyz-uc.a.run.app"]
