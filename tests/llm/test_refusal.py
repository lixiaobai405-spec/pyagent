from types import SimpleNamespace as NS
import pytest
from python_agent.llm.translate import from_openai_response


@pytest.mark.parametrize("content,refusal,finish,expected", [
    (None, "Cannot assist.", "stop", "Cannot assist."),
    ("Partial answer", "Cannot continue.", "stop", "Partial answer\nCannot continue."),
    (None, None, "content_filter", "模型响应被内容过滤，未返回可显示内容。"),
    ("Filtered prefix", None, "content_filter", "Filtered prefix"),
    ("answer", None, "stop", "answer"),
])
def test_visible_response(content, refusal, finish, expected):
    response = NS(choices=[NS(finish_reason=finish, message=NS(content=content, refusal=refusal))], usage=None)
    result = from_openai_response(response)
    assert result.text == expected
    assert result.stop_reason == "end_turn"
    assert result.is_complete is (finish != "content_filter")
