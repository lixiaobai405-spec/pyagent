# tests/llm/test_translate.py
import json

import pytest

from python_agent.llm.translate import to_openai_messages, to_openai_tools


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
