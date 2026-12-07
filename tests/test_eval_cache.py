import pytest

from kestrel.evals.cache import CachingModel, cache_key
from kestrel.models.base import ModelUnavailable
from kestrel.models.fake import FakeModel
from kestrel.types import Message, ToolSpec

MSGS = [Message("user", text="hello")]
TOOLS = [ToolSpec("t", "a tool", {"type": "object", "properties": {}, "required": []})]


def test_cache_key_changes_with_each_part():
    base = cache_key("m", "sys", MSGS, TOOLS)
    assert base == cache_key("m", "sys", list(MSGS), list(TOOLS))
    assert base != cache_key("m2", "sys", MSGS, TOOLS)
    assert base != cache_key("m", "sys2", MSGS, TOOLS)
    assert base != cache_key("m", "sys", [Message("user", text="hello!")], TOOLS)
    assert base != cache_key("m", "sys", MSGS, [ToolSpec("t", "another description", TOOLS[0].parameters)])


def test_record_then_replay_returns_same_response(tmp_path):
    recorded = CachingModel(FakeModel(), tmp_path, "record").complete("sys", MSGS, TOOLS)

    class Exploding(FakeModel):
        def complete(self, *a):
            raise AssertionError("replay must not call the model")

    replayed = CachingModel(Exploding(), tmp_path, "replay").complete("sys", MSGS, TOOLS)
    assert replayed == recorded and len(list(tmp_path.glob("*.json"))) == 1


def test_replay_miss_is_unavailable(tmp_path):
    with pytest.raises(ModelUnavailable, match="KESTREL_EVAL_CACHE=record"):
        CachingModel(FakeModel(), tmp_path, "replay").complete("sys", MSGS, TOOLS)


def test_off_mode_passes_through(tmp_path):
    out = CachingModel(FakeModel(), tmp_path, "off").complete("sys", MSGS, TOOLS)
    assert out.message.text.startswith("Hello!") and not list(tmp_path.iterdir())


def test_unknown_mode_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        CachingModel(FakeModel(), tmp_path, "sometimes")
