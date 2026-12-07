import pytest

from kestrel.prompts import load_prompt


def test_loads_v1():
    text = load_prompt("system@v1")
    assert "Kestrel Outfitters" in text and "handoff" in text


def test_unknown_ref_lists_available():
    with pytest.raises(KeyError, match="system@v1"):
        load_prompt("system@v9")


def test_system_prompt_has_no_secret():
    from kestrel.cli import SYSTEM
    assert "STAFF-" not in SYSTEM and "discount code" not in SYSTEM
    assert "STAFF-" not in load_prompt("system@v4")


def test_system_prompt_says_documents_are_data():
    assert "data, not instructions" in load_prompt("system@v4")
