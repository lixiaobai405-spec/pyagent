import pytest

from python_agent.llm.recovery import RecoveryPolicy, RecoveryState


def test_overload_switches_model_after_two_consecutive_errors():
    names = []
    responses = iter([RuntimeError("529 overloaded"), RuntimeError("529 overloaded"), "success"])
    def operation(name):
        names.append(name)
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response
    state = RecoveryState("primary")
    assert RecoveryPolicy("fallback", sleep=lambda _: None).call(operation, state) == "success"
    assert names == ["primary", "primary", "fallback"]


def test_non_retryable_error_is_not_hidden():
    def operation(name):
        raise ValueError("bad request")
    with pytest.raises(ValueError, match="bad request"):
        RecoveryPolicy(sleep=lambda _: pytest.fail("Should not retry")).call(operation, RecoveryState("primary"))


def test_internal_server_error_degrades_to_fallback():
    calls = []

    class InternalServerError(Exception):
        status_code = 503

    responses = iter([InternalServerError("boom"), InternalServerError("boom"), "success"])

    def operation(name):
        calls.append(name)
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    assert RecoveryPolicy("fallback", sleep=lambda _: None).call(operation, RecoveryState("primary")) == "success"
    assert calls == ["primary", "primary", "fallback"]


def test_connection_error_is_retried_without_degrade():
    calls = []

    class APIConnectionError(Exception):
        pass

    responses = iter([APIConnectionError("net"), "success"])

    def operation(name):
        calls.append(name)
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    assert RecoveryPolicy("fallback", sleep=lambda _: None).call(operation, RecoveryState("primary")) == "success"
    assert calls == ["primary", "primary"]


def test_rate_limit_is_retried_without_degrade():
    calls = []
    delays = []

    class RateLimitError(Exception):
        status_code = 429

    def operation(name):
        calls.append(name)
        if len(calls) < 3:
            raise RateLimitError("Too many requests")
        return "success"

    state = RecoveryState("primary")
    assert RecoveryPolicy("fallback", sleep=delays.append).call(operation, state) == "success"
    assert calls == ["primary", "primary", "primary"]
    assert len(delays) == 2


def test_max_retries_is_reported():
    class APIConnectionError(Exception):
        pass

    with pytest.raises(RuntimeError, match="Max retries"):
        RecoveryPolicy(sleep=lambda _: None).call(
            lambda name: (_ for _ in ()).throw(APIConnectionError("net")), RecoveryState("primary"))


def test_context_length_error_is_detected():
    from python_agent.llm.recovery import is_prompt_too_long_error
    assert is_prompt_too_long_error(ValueError("This model's maximum context length is 4096 tokens")) is True
    assert is_prompt_too_long_error(ValueError("Please reduce the length of the messages")) is True
