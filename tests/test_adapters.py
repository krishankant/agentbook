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


def _status_error(sdk, cls, status: int):
    import httpx2

    request = httpx2.Request("POST", "https://api.example/v1")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


def _openai_raising(exc):
    from kestrel.models.openai_compat import OpenAICompatModel

    model = OpenAICompatModel("m", base_url="https://api.example/v1", api_key="k")

    def boom(**_):
        raise exc

    model._client.chat.completions.create = boom
    return model


def test_openai_timeout_rate_limit_and_5xx_are_transient():
    import httpx2
    import openai
    import pytest

    from kestrel.models.base import TransientModelError

    for exc in (openai.APITimeoutError(request=httpx2.Request("POST", "https://api.example/v1")),
                _status_error(openai, openai.RateLimitError, 429),
                _status_error(openai, openai.InternalServerError, 503)):
        with pytest.raises(TransientModelError):
            _openai_raising(exc).complete("s", [Message(role="user", text="hi")], [])


def test_openai_bad_request_is_not_transient():
    import openai
    import pytest

    from kestrel.models.base import ModelError, TransientModelError

    with pytest.raises(ModelError) as info:
        _openai_raising(_status_error(openai, openai.BadRequestError, 400)).complete(
            "s", [Message(role="user", text="hi")], [])
    assert not isinstance(info.value, TransientModelError)


def test_anthropic_timeout_is_transient_not_unreachable():
    import httpx2
    import anthropic
    import pytest

    from kestrel.models.anthropic import AnthropicModel
    from kestrel.models.base import ModelUnavailable, TransientModelError

    for exc in (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.example/v1")),
                _status_error(anthropic, anthropic.RateLimitError, 429),
                _status_error(anthropic, anthropic.InternalServerError, 500)):
        model = AnthropicModel("m", api_key="k")

        def boom(exc=exc, **_):
            raise exc

        model._client.messages.create = boom
        with pytest.raises(TransientModelError) as info:
            model.complete("s", [Message(role="user", text="hi")], [])
        assert not isinstance(info.value, ModelUnavailable)


def test_adapters_pass_the_retry_deadline_as_a_per_call_timeout():
    # Final review: RetryingModel sets call_timeout to the time left; the SDK call must honour it.
    from kestrel.models.anthropic import AnthropicModel
    from kestrel.models.openai_compat import OpenAICompatModel

    for model, target in ((OpenAICompatModel("m", api_key="k"), "chat.completions"),
                          (AnthropicModel("m", api_key="k"), "messages")):
        seen = {}

        def capture(**kwargs):
            seen.update(kwargs)
            raise RuntimeError("stop here")

        holder = model._client.chat.completions if target == "chat.completions" else model._client.messages
        holder.create = capture
        assert model.call_timeout is None  # nothing set: the adapter's own timeout applies
        model.call_timeout = 12.5
        try:
            model.complete("s", [Message(role="user", text="hi")], [])
        except RuntimeError:
            pass
        assert seen["timeout"] == 12.5, target


def test_a_blank_openai_base_url_means_the_default(monkeypatch):
    # Final review: deploy/env.example lists OPENAI_BASE_URL= empty; with `docker run --env-file`, the SDK
    # took "" as the address and every chat failed.
    from kestrel.models.openai_compat import OpenAICompatModel

    monkeypatch.setenv("OPENAI_BASE_URL", "")
    assert str(OpenAICompatModel("m", api_key="k")._client.base_url).startswith("https://api.openai.com/")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://llm.shop.example/v1")
    assert str(OpenAICompatModel("m", api_key="k")._client.base_url).startswith("https://llm.shop.example/v1")
