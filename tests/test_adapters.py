from kestrel.models.anthropic import from_anthropic_response, to_anthropic_messages
from kestrel.models.openai_compat import from_openai_response, to_openai_messages
from kestrel.types import Message, ToolCall, ToolResult

HISTORY = [
    Message(role="user", text="where is K-1001?"),
    Message(role="assistant", tool_calls=(ToolCall("t1", "lookup_order", {"order_id": "K-1001"}),)),
    Message(role="user", tool_results=(ToolResult("t1", '{"status": "shipped"}'),)),
]


def test_anthropic_request_shape():
    out = to_anthropic_messages(HISTORY)
    assert out[1]["content"][0] == {"type": "tool_use", "id": "t1", "name": "lookup_order", "input": {"order_id": "K-1001"}}
    assert out[2]["content"][0]["type"] == "tool_result" and out[2]["content"][0]["tool_use_id"] == "t1"


def test_anthropic_response_parsed():
    resp = from_anthropic_response({
        "content": [{"type": "text", "text": "Let me check."},
                    {"type": "tool_use", "id": "t2", "name": "check_stock", "input": {"item": "tent"}}],
        "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5},
    })
    assert resp.stop_reason == "tool_use"
    assert resp.message.tool_calls[0].arguments == {"item": "tent"}
    assert resp.usage.total == 15


def test_openai_request_shape():
    out = to_openai_messages(HISTORY, system="be nice")
    assert out[0] == {"role": "system", "content": "be nice"}
    assert out[2]["tool_calls"][0]["function"]["name"] == "lookup_order"
    assert out[3] == {"role": "tool", "tool_call_id": "t1", "content": '{"status": "shipped"}'}


def test_openai_response_parsed_with_bad_json_args():
    resp = from_openai_response({
        "choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "check_stock", "arguments": "{not json"}}]}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 4},
    })
    assert resp.stop_reason == "tool_use"
    assert resp.message.tool_calls[0].arguments == {"_raw": "{not json"}


def test_timeout_is_not_reported_as_unreachable():
    import httpx2
    import openai
    import pytest

    from kestrel.models.base import ModelError, ModelUnavailable
    from kestrel.models.openai_compat import OpenAICompatModel

    model = OpenAICompatModel("m", base_url="http://localhost:11434/v1", api_key="ollama")

    def boom(**_):
        raise openai.APITimeoutError(request=httpx2.Request("POST", "http://localhost:11434/v1"))

    model._client.chat.completions.create = boom
    with pytest.raises(ModelError, match="timed out") as info:
        model.complete("s", [Message(role="user", text="hi")], [])
    assert not isinstance(info.value, ModelUnavailable)


def test_local_ollama_turns_thinking_off():
    from kestrel.models.openai_compat import OpenAICompatModel

    model = OpenAICompatModel("m", base_url="http://localhost:11434/v1", api_key="ollama")
    seen = {}

    def capture(**kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop here")

    model._client.chat.completions.create = capture
    try:
        model.complete("s", [Message(role="user", text="hi")], [])
    except RuntimeError:
        pass
    assert seen["reasoning_effort"] == "none"
