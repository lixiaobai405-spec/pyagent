# tests/llm/test_translate.py
import json

import pytest

from python_agent.llm.translate import (from_openai_response, to_openai_messages,
                                        to_openai_tools)


def test_tool_schema_is_wrapped_as_function():
    tools = [{"name": "read_file", "description": "读文件",
              "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}]
    assert to_openai_tools(tools) == [{
        "type": "function",
        "function": {"name": "read_file", "description": "读文件",
                     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    }]


def test_system_prompt_becomes_first_message():
    messages = to_openai_messages([{"role": "user", "content": "hi"}], system="be brief")
    assert messages == [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


def test_empty_system_is_not_sent():
    assert to_openai_messages([{"role": "user", "content": "hi"}]) == [{"role": "user", "content": "hi"}]


def test_text_blocks_are_joined():
    messages = to_openai_messages([{"role": "user", "content": [{"type": "text", "text": "a"},
                                                               {"type": "text", "text": "b"}]}])
    assert messages == [{"role": "user", "content": "ab"}]


def test_assistant_tool_use_becomes_tool_calls():
    messages = to_openai_messages([
        {"role": "user", "content": "read"},
        {"role": "assistant", "content": [{"type": "text", "text": "好"},
                                          {"type": "tool_use", "id": "c1", "name": "read_file",
                                           "input": {"path": "a.txt"}}]},
    ])
    assert messages[1] == {
        "role": "assistant", "content": "好",
        "tool_calls": [{"id": "c1", "type": "function",
                        "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"}, ensure_ascii=False)}}],
    }


def test_assistant_with_only_tool_use_has_null_content():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "t", "input": {}}]},
    ])
    assert messages[0]["content"] is None and messages[0]["tool_calls"][0]["id"] == "c1"


def test_empty_assistant_message_is_skipped():
    assert to_openai_messages([{"role": "assistant", "content": []}]) == []


def test_thinking_is_dropped_by_default():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "推理"},
                                          {"type": "text", "text": "答"}]},
    ], keep_reasoning=False)
    assert messages == [{"role": "assistant", "content": "答"}]


def test_thinking_is_replayed_when_enabled():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "推理"},
                                          {"type": "text", "text": "答"}]},
    ], keep_reasoning=True)
    assert messages == [{"role": "assistant", "content": "答", "reasoning_content": "推理"}]


def test_multiple_tool_results_split_into_separate_messages():
    messages = to_openai_messages([
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "c1", "name": "a", "input": {}},
            {"type": "tool_use", "id": "c2", "name": "b", "input": {}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": "one"},
            {"type": "tool_result", "tool_use_id": "c2", "content": "two"}]},
    ])
    assert messages[1] == {"role": "tool", "tool_call_id": "c1", "content": "one"}
    assert messages[2] == {"role": "tool", "tool_call_id": "c2", "content": "two"}


def test_tool_results_come_before_text_blocks():
    messages = to_openai_messages([
        {"role": "user", "content": [{"type": "text", "text": "补充说明"},
                                     {"type": "tool_result", "tool_use_id": "c1", "content": "out"}]},
    ])
    assert [message["role"] for message in messages] == ["tool", "user"]
    assert messages[1]["content"] == "补充说明"


def test_tool_result_with_text_blocks_inside_is_flattened():
    messages = to_openai_messages([
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1",
                                      "content": [{"type": "text", "text": "line1"},
                                                  {"type": "text", "text": "line2"}]}]},
    ])
    assert messages == [{"role": "tool", "tool_call_id": "c1", "content": "line1line2"}]


def test_response_maps_text_tool_calls_and_usage():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="tool_calls", message=NS(
        content="思考后调用", reasoning_content="内部推理",
        tool_calls=[NS(id="c1", function=NS(name="read_file", arguments='{"path": "a.txt"}'))]))],
        usage=NS(prompt_tokens=11, completion_tokens=7))
    result = from_openai_response(response, keep_reasoning=True)
    assert result.stop_reason == "tool_use"
    assert (result.input_tokens, result.output_tokens) == (11, 7)
    assert [block["type"] for block in result.content] == ["thinking", "text", "tool_use"]
    assert result.tool_calls[0].input == {"path": "a.txt"}


def test_response_drops_reasoning_when_disabled():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="stop", message=NS(content="答", reasoning_content="推理"))],
                  usage=NS(prompt_tokens=1, completion_tokens=1))
    assert [block["type"] for block in from_openai_response(response, keep_reasoning=False).content] == ["text"]


@pytest.mark.parametrize("finish,expected", [("stop", "end_turn"), ("tool_calls", "tool_use"),
                                             ("length", "max_tokens"), ("content_filter", "end_turn")])
def test_finish_reason_mapping(finish, expected):
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason=finish, message=NS(content="x"))],
                  usage=NS(prompt_tokens=1, completion_tokens=1))
    assert from_openai_response(response).stop_reason == expected


def test_truncated_tool_calls_are_dropped():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="length", message=NS(
        content="写到一半", tool_calls=[NS(id="c1", function=NS(name="write", arguments='{"pa'))]))],
        usage=NS(prompt_tokens=1, completion_tokens=1))
    result = from_openai_response(response)
    assert result.stop_reason == "max_tokens" and result.tool_calls == []


def test_invalid_arguments_raise_value_error():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="tool_calls", message=NS(
        content=None, tool_calls=[NS(id="c1", function=NS(name="write", arguments="not json"))]))],
        usage=NS(prompt_tokens=1, completion_tokens=1))
    with pytest.raises(ValueError, match="JSON"):
        from_openai_response(response)
