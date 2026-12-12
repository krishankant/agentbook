import pytest

from kestrel.loop import Agent
from kestrel.models.base import ModelError, ModelUnavailable, TransientModelError
from kestrel.resilience import RetryingModel
from kestrel.tools import Tool, ToolRegistry
from kestrel.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

ANSWER = ModelResponse(Message(role="assistant", text="ok"), "end_turn", Usage(1, 1))


class Flaky:
    """Raises the given errors in order, then answers."""

    name = "flaky"

    def __init__(self, errors, then=ANSWER):
        self.errors = list(errors)
        self.then = then
        self.calls = 0

    def complete(self, system, messages, tools):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.then


class FakeTime:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _retrying(inner, t, **kw):
    return RetryingModel(inner, sleep=t.sleep, clock=t.clock, rand=lambda: 1.0, **kw)


def test_retry_succeeds_after_transient_errors():
    t = FakeTime()
    inner = Flaky([TransientModelError("429"), TransientModelError("503")])
    model = _retrying(inner, t)
    assert model.complete("s", [], []).message.text == "ok"
    assert inner.calls == 3
    assert t.slept == [0.5, 1.0]  # base * 2**n, times rand() = 1.0 here


def test_full_jitter_scales_the_sleep():
    t = FakeTime()
    model = RetryingModel(Flaky([TransientModelError("x")]), sleep=t.sleep, clock=t.clock, rand=lambda: 0.25)
    model.complete("s", [], [])
    assert t.slept == [0.125]


def test_sleep_is_capped():
    t = FakeTime()
    model = _retrying(Flaky([TransientModelError("x")] * 5), t, attempts=6, base=4.0, cap=5.0, deadline=1000)
    model.complete("s", [], [])
    assert max(t.slept) == 5.0


def test_retry_gives_up_after_attempts():
    t = FakeTime()
    inner = Flaky([TransientModelError("x")] * 10)
    with pytest.raises(TransientModelError):
        _retrying(inner, t, attempts=3).complete("s", [], [])
    assert inner.calls == 3


def test_retry_backoff_bounded_by_deadline():
    t = FakeTime()
    inner = Flaky([TransientModelError("x")] * 10)
    model = _retrying(inner, t, attempts=10, base=4.0, cap=60.0, deadline=10.0)
    with pytest.raises(TransientModelError):
        model.complete("s", [], [])
    assert t.now <= 10.0  # it never sleeps past the deadline: 4 + then 8 would reach 12
    assert t.slept == [4.0]


def test_deadline_is_shared_across_calls_of_one_request():
    t = FakeTime()
    model = _retrying(Flaky([]), t, deadline=10.0)
    model.complete("s", [], [])          # the first call starts the clock
    t.now = 9.9
    model.inner = Flaky([TransientModelError("x")])
    with pytest.raises(TransientModelError):  # a 0.5 s sleep would pass the deadline
        model.complete("s", [], [])


def test_retry_gives_up_on_unavailable():
    t = FakeTime()
    inner = Flaky([ModelUnavailable("no key")])
    with pytest.raises(ModelUnavailable):
        _retrying(inner, t).complete("s", [], [])
    assert inner.calls == 1 and t.slept == []


def test_plain_model_error_is_not_retried():
    t = FakeTime()
    inner = Flaky([ModelError("bad request")])
    with pytest.raises(ModelError):
        _retrying(inner, t).complete("s", [], [])
    assert inner.calls == 1


def test_tools_never_retried():
    """A transient failure on the step after a tool ran retries the model call, never the tool."""
    runs = []
    registry = ToolRegistry([Tool(ToolSpec("start_return", "start a return", {"type": "object", "properties": {}}),
                                  lambda **_: runs.append(1) or "R-0001")])
    call = ModelResponse(Message(role="assistant", tool_calls=(ToolCall("c1", "start_return", {}),)),
                         "tool_use", Usage(1, 1))

    class Script:
        name = "script"

        def __init__(self):
            self.steps = [call, TransientModelError("503"), TransientModelError("503"), ANSWER]

        def complete(self, system, messages, tools):
            step = self.steps.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

    t = FakeTime()
    agent = Agent(_retrying(Script(), t), registry, "system")
    result = agent.run("return it")
    assert result.text == "ok"
    assert runs == [1]


def test_name_is_the_inner_models():
    assert RetryingModel(Flaky([])).name == "flaky"


class SlowTimingOut:
    """Each call runs until its timeout, then times out: the slow provider the final review described."""

    name = "slow"

    def __init__(self, t, adapter_timeout=120.0):
        self.t, self.adapter_timeout, self.call_timeout, self.timeouts = t, adapter_timeout, None, []

    def complete(self, system, messages, tools):
        timeout = self.call_timeout or self.adapter_timeout
        self.timeouts.append(timeout)
        self.t.now += timeout
        raise TransientModelError("timed out")


def test_each_attempt_is_bounded_by_the_time_left():
    # Final review: the deadline only governed sleeps; one attempt could run 120 s (Cloud Run kills at 60).
    t = FakeTime()
    inner = SlowTimingOut(t)
    with pytest.raises(TransientModelError):
        _retrying(inner, t, attempts=5, deadline=45.0).complete("s", [], [])
    assert t.now <= 45.0 and inner.timeouts[0] == 45.0


def test_no_attempt_starts_with_under_a_second_left():
    t = FakeTime()
    inner = Flaky([TransientModelError("x")] * 10)
    inner.call_timeout = None
    model = _retrying(inner, t, attempts=10, base=4.0, cap=60.0, deadline=4.5)
    with pytest.raises(TransientModelError):
        model.complete("s", [], [])
    assert inner.calls == 1  # after sleeping 4 s, 0.5 s is too little to start another call
