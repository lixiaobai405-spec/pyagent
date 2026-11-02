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
