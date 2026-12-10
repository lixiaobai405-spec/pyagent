import pytest
from python_agent.llm.recovery import classify, RecoveryPolicy, RecoveryState


@pytest.mark.parametrize("status,expected", [(400,(False,False)),(401,(False,False)),(403,(False,False)),(404,(False,False)),(422,(False,False)),(429,(True,False)),(503,(True,True))])
def test_http_status_overrides_body_numbers(status, expected):
    error = RuntimeError("requested 5290 tokens and 4290 input tokens")
    error.status_code = status
    assert classify(error) == expected


def test_context_without_status_is_not_retried():
    assert classify(ValueError("maximum context length: 529 tokens")) == (False, False)


def test_arbitrary_numbers_are_not_http_statuses():
    assert classify(ValueError("requested 5290 tokens")) == (False, False)


@pytest.mark.parametrize("message,expected", [("HTTP 429: rate limited", (True, False)),
                                             ("status code: 503", (True, True)),
                                             ("529 overloaded", (True, True))])
def test_explicit_fallback_hints_still_work(message, expected):
    assert classify(RuntimeError(message)) == expected


def test_exhaustion_preserves_original_cause():
    class APIConnectionError(Exception):
        pass
    original = APIConnectionError("offline connection failure")
    def operation(name):
        raise original
    with pytest.raises(RuntimeError, match="Max retries") as caught:
        RecoveryPolicy(sleep=lambda _: None).call(operation, RecoveryState("fake"))
    assert caught.value.__cause__ is original
