from types import SimpleNamespace as NS

import pytest

from python_agent.config import Settings
from python_agent.llm.providers import provider_for
from python_agent.llm.responses import ResponsesModel
from python_agent.llm.responses_translate import from_responses, to_responses_input
from python_agent.session import AgentSession


def response(output, **overrides):
    return NS(**{**dict(status="completed", output=output, usage=NS(input_tokens=100, output_tokens=20),
                       model="mimo-v2.6-flash"), **overrides})


def message(text="done"):
    return {"type": "message", "content": [{"type": "output_text", "text": text}]}


def test_responses_tool_roundtrip_with_reasoning_and_usage(tmp_path):
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"}
    tool_call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read_file",
                 "status": "completed", "arguments": '{"path":"hello.txt"}'}
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return response([reasoning, tool_call])
        # Reproduce the service repeating a successful read without continuation guidance.
        instruction = kwargs.get("instructions", "")
        if tool_call not in kwargs["input"] or "return the answer now" not in instruction:
            return response([tool_call])
        return response([message("read done")])

    (tmp_path / "hello.txt").write_text("hello", encoding="utf-8")
    settings = Settings(tmp_path, protocol="openai_responses", model="mimo-v2.6-flash",
                        base_url="https://api.xiaomimimo.com/v1", enable_memory=False, max_turns=2)
    with AgentSession(settings, client=NS(responses=NS(create=create))) as session:
        result = session.submit("read hello.txt")
        assert result.status == "allow" and result.text == "read done"
        records = session.components.usage.records()
        assert len(records) == 2 and {r["purpose"] for r in records} == {"main"}
        assert records[0]["turn_id"] == records[1]["turn_id"]
    assert calls[0]["store"] is False
    assert calls[0]["max_output_tokens"] == 8000
    assert calls[0]["tools"][0]["type"] == "function"
    assert "function" not in calls[0]["tools"][0]
    assert "return the answer now" not in calls[0]["instructions"]
    replay = calls[1]["input"]
    assert replay.index(reasoning) < replay.index(tool_call)
    assert any(i.get("type") == "function_call_output" and i["call_id"] == "call_1" and "hello" in i["output"] for i in replay)
    assert "previous_response_id" not in calls[1]


def test_refusal_and_filter_are_visible():
    result = from_responses(response([{"type": "message", "content": [{"type": "refusal", "refusal": "不能执行"}]}]))
    assert result.text == "不能执行" and result.is_complete
    result = from_responses(response([], status="incomplete", incomplete_details=NS(reason="content_filter")))
    assert "过滤" in result.text and result.stop_reason == "end_turn" and not result.is_complete
    result = from_responses(response([message("保留的部分文本")], status="incomplete",
                                     incomplete_details=NS(reason="content_filter")))
    assert result.text == "保留的部分文本" and result.stop_reason == "end_turn" and not result.is_complete


def test_reasoning_only_response_does_not_complete_a_session(tmp_path):
    reasoning = {"type": "reasoning", "id": "rs_empty", "summary": []}
    client = NS(responses=NS(create=lambda **_: response([reasoning])))
    settings = Settings(tmp_path, protocol="openai_responses", model="mimo-v2.6-flash", enable_memory=False)
    with AgentSession(settings, client=client) as session:
        result = session.submit("read hello.txt")
    assert result.status == "error" and "EmptyResponsesOutputError" in result.reason


def test_truncated_call_does_not_parse_or_execute_partial_json():
    result = from_responses(response([{"type": "function_call", "arguments": '{"x":'}],
                                     status="incomplete", incomplete_details=NS(reason="max_output_tokens")))
    assert result.stop_reason == "max_tokens" and not result.tool_calls and not result.is_complete


@pytest.mark.parametrize("status", ["failed", "cancelled", "queued", "in_progress"])
def test_unfinished_or_failed_response_is_error(status):
    with pytest.raises(ValueError):
        from_responses(response([], status=status))


def test_unknown_incomplete_reason_is_error():
    with pytest.raises(ValueError):
        from_responses(response([], status="incomplete", incomplete_details=NS(reason="unknown")))


def test_arguments_are_validated():
    with pytest.raises(ValueError):
        from_responses(response([{"type": "function_call", "arguments": "{"}]))


def test_provider_and_config_aliases(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_PROTOCOL", "openai_responses")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "wrong-key")
    settings = Settings.load(tmp_path)
    assert settings.api_key == "test-key"
    model = provider_for(settings).create_model(NS(), settings)
    assert isinstance(model, ResponsesModel)
    assert not model.mimo_continuation
    assert Settings(tmp_path).protocol == "anthropic"


def test_multiple_function_outputs_keep_order():
    items = to_responses_input([{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "a", "content": "one"},
        {"type": "tool_result", "tool_use_id": "b", "content": "two"},
        {"type": "text", "text": "continue"}]}])
    assert [i.get("call_id") for i in items] == ["a", "b", None]
