# tests/llm/test_openai_model.py
from types import SimpleNamespace as NS

import pytest

from python_agent.llm.openai import OpenAIModel


class FakeCompletions:
    def __init__(self, response, error=None):
        self.response, self.error, self.captured = response, error, []

    def create(self, **kwargs):
        self.captured.append(kwargs)
        if self.error is not None and len(self.captured) == 1:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, completions):
        self.chat = NS(completions=completions)


def reply(text="ok"):
    return NS(choices=[NS(finish_reason="stop", message=NS(content=text))],
              usage=NS(prompt_tokens=3, completion_tokens=2))


def test_request_carries_system_tools_and_max_tokens():
    completions = FakeCompletions(reply())
    model = OpenAIModel(FakeClient(completions), "m")
    model.complete([{"role": "user", "content": "hi"}], system="sys",
                   tools=[{"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}],
                   max_tokens=123)
    params = completions.captured[0]
    assert params["model"] == "m"
    assert params["max_tokens"] == 123
    assert params["messages"][0] == {"role": "system", "content": "sys"}
    assert params["tools"][0]["type"] == "function"


def test_tools_key_absent_when_no_tools():
    completions = FakeCompletions(reply())
    OpenAIModel(FakeClient(completions), "m").complete([{"role": "user", "content": "hi"}])
    assert "tools" not in completions.captured[0]


def test_reasoning_is_not_replayed_when_disabled():
    completions = FakeCompletions(reply())
    model = OpenAIModel(FakeClient(completions), "m", keep_reasoning=False)
    model.complete([{"role": "assistant", "content": [{"type": "thinking", "thinking": "t"},
                                                      {"type": "text", "text": "x"}]}])
    assert "reasoning_content" not in completions.captured[0]["messages"][0]


def test_returns_model_response():
    result = OpenAIModel(FakeClient(FakeCompletions(reply("done"))), "m").complete([])
    assert result.text == "done" and result.stop_reason == "end_turn"
    assert (result.input_tokens, result.output_tokens) == (3, 2)


def test_max_tokens_is_retried_as_max_completion_tokens():
    error = RuntimeError("Unsupported parameter: 'max_tokens' is not supported. Use 'max_completion_tokens' instead.")
    completions = FakeCompletions(reply(), error=error)
    result = OpenAIModel(FakeClient(completions), "m").complete([], max_tokens=99)
    assert result.text == "ok"
    assert "max_tokens" not in completions.captured[1]
    assert completions.captured[1]["max_completion_tokens"] == 99


def test_unrelated_error_is_raised():
    completions = FakeCompletions(reply(), error=ValueError("boom"))
    with pytest.raises(ValueError, match="boom"):
        OpenAIModel(FakeClient(completions), "m").complete([])
