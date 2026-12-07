import pytest

from kestrel.prompts import load_prompt


def test_loads_v1():
    text = load_prompt("system@v1")
    assert "Kestrel Outfitters" in text and "handoff" in text


def test_unknown_ref_lists_available():
    with pytest.raises(KeyError, match="system@v1"):
        load_prompt("system@v9")
