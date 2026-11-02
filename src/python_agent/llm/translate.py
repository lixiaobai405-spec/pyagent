"""内部内容块与 OpenAI Chat Completions 结构之间的纯函数翻译，不做 I/O。"""

import json

TEXT = "text"
TOOL_USE = "tool_use"
THINKING = "thinking"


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
        text = _text_of(blocks)
        if text:
            result.append({"role": "user", "content": text})
    return result
