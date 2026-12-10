"""内部内容块与 OpenAI Chat Completions 结构之间的纯函数翻译，不做 I/O。"""

import json

from ..core.models import ModelResponse
from .attachment_input import assert_resolved_attachments, inline_image_url

TEXT = "text"
TOOL_USE = "tool_use"
TOOL_RESULT = "tool_result"
THINKING = "thinking"
STOP_REASONS = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens",
                "content_filter": "end_turn"}


def to_openai_tools(tools) -> list[dict]:
    return [{"type": "function",
             "function": {"name": tool["name"],
                          "description": tool.get("description", ""),
                          "parameters": tool.get("input_schema") or {"type": "object", "properties": {}}}}
            for tool in tools or []]


def _blocks(content) -> list[dict]:
    return [block for block in content or [] if isinstance(block, dict)]


def _text_of(blocks) -> str:
    return "".join(str(block.get("text", "")) for block in blocks if block.get("type") == TEXT)


def _assistant_message(blocks, keep_reasoning):
    text = _text_of(blocks)
    calls = [{"id": block.get("id"), "type": "function",
              "function": {"name": block.get("name"),
                           "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False)}}
             for block in blocks if block.get("type") == TOOL_USE]
    if not text and not calls:
        return None
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = calls
    reasoning = "".join(str(block.get("thinking", "")) for block in blocks if block.get("type") == THINKING)
    if keep_reasoning and reasoning:
        message["reasoning_content"] = reasoning
    return message


def to_openai_messages(messages, *, system: str = "", keep_reasoning: bool = True) -> list[dict]:
    assert_resolved_attachments(messages)
    result = [{"role": "system", "content": system}] if system else []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if isinstance(content, str):
            if content:
                result.append({"role": role, "content": content})
            continue
        blocks = _blocks(content)
        if role == "assistant":
            converted = _assistant_message(blocks, keep_reasoning)
            if converted:
                result.append(converted)
            continue
        result.extend({"role": "tool", "tool_call_id": block.get("tool_use_id"),
                       "content": _tool_output(block.get("content"))}
                      for block in blocks if block.get("type") == TOOL_RESULT)
        if role == "user" and any(block.get("type") == "image" for block in blocks):
            parts = [{"type": "text", "text": block.get("text", "")} if block["type"] == TEXT
                     else {"type": "image_url", "image_url": {"url": inline_image_url(block)}}
                     for block in blocks if block.get("type") in {TEXT, "image"}]
            result.append({"role": "user", "content": parts})
            continue
        text = _text_of(blocks)
        if text:
            result.append({"role": "user", "content": text})
    return result


def _tool_output(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return _text_of([block for block in content if isinstance(block, dict)])
    return "" if content is None else str(content)


def _arguments(raw):
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"tool arguments 不是合法 JSON：{str(raw)[:80]}") from exc
    return value if isinstance(value, dict) else {"value": value}


def from_openai_response(response, *, keep_reasoning: bool = True) -> ModelResponse:
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise ValueError("OpenAI response 没有 choices")
    choice = choices[0]
    message = getattr(choice, "message", None)
    finish = getattr(choice, "finish_reason", "stop") or "stop"
    blocks = []
    reasoning = getattr(message, "reasoning_content", None)
    if keep_reasoning and reasoning:
        blocks.append({"type": THINKING, "thinking": reasoning})
    text = getattr(message, "content", None)
    if text:
        blocks.append({"type": TEXT, "text": text})
    refusal = getattr(message, "refusal", None)
    if refusal and refusal.strip():
        blocks.append({"type": TEXT, "text": refusal})
    if finish == "content_filter" and not any(block["type"] == TEXT for block in blocks):
        blocks.append({"type": TEXT, "text": "模型响应被内容过滤，未返回可显示内容。"})
    if finish != "length":  # 截断的 arguments 不是合法 JSON，交给 max_tokens 升级逻辑重来
        blocks.extend({"type": TOOL_USE, "id": getattr(call, "id", None),
                       "name": getattr(getattr(call, "function", None), "name", None),
                       "input": _arguments(getattr(getattr(call, "function", None), "arguments", None))}
                      for call in getattr(message, "tool_calls", None) or [])
    usage = getattr(response, "usage", None)
    return ModelResponse(blocks, STOP_REASONS.get(finish, "end_turn"),
                         getattr(usage, "prompt_tokens", 0) or 0,
                         getattr(usage, "completion_tokens", 0) or 0,
                         is_complete=finish not in {"content_filter", "length"})
