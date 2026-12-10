"""Responses 项目列表与内部 Anthropic 风格内容块之间的纯函数转换。"""

import json

from ..core.models import ModelResponse, block_value as value
from .attachment_input import assert_resolved_attachments, inline_image_url
from .translate import _arguments, _tool_output


class EmptyResponsesOutputError(ValueError):
    """The endpoint completed the request without an answer or executable tool call."""


def to_responses_tools(tools):
    return [{"type": "function", "name": tool["name"],
             "description": tool.get("description", ""),
             "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
             "strict": False} for tool in tools or []]


def to_responses_input(messages):
    assert_resolved_attachments(messages)
    items = []
    for message in messages:
        role, content = message["role"], message.get("content")
        if isinstance(content, str):
            if content:
                items.append({"role": role, "content": content})
            continue
        if role == "user" and any(value(block, "type") == "image" for block in content or ()):
            parts = [{"type": "input_text", "text": value(block, "text", "")}
                     if value(block, "type") == "text"
                     else {"type": "input_image", "image_url": inline_image_url(block)}
                     for block in content if value(block, "type") in {"text", "image"}]
            items.append({"role": role, "content": parts})
            continue
        for block in content or []:
            kind = value(block, "type")
            if kind == "responses_item":
                # 保留 reasoning 的签名/加密内容，不能用可读摘要重建。
                items.append(dict(block["item"]))
            elif kind == "text":
                items.append({"role": role, "content": value(block, "text", "")})
            elif kind == "tool_use":
                if "responses_item" in block:
                    items.append(dict(block["responses_item"]))
                else:
                    items.append({"type": "function_call", "call_id": block["id"],
                                  "name": block["name"],
                                  "arguments": json.dumps(block.get("input", {}), ensure_ascii=False)})
            elif kind == "tool_result":
                items.append({"type": "function_call_output", "call_id": block["tool_use_id"],
                              "output": _tool_output(block.get("content"))})
    return items


def _dump(item):
    return dict(item) if isinstance(item, dict) else item.model_dump(mode="json", exclude_none=True)


def from_responses(response):
    status = value(response, "status", "completed")
    if status not in {"completed", "incomplete"}:
        raise ValueError(f"Responses 返回非完成状态：{status}")
    reason = value(value(response, "incomplete_details"), "reason")
    if status == "incomplete" and reason not in {"max_output_tokens", "content_filter"}:
        raise ValueError("Responses 返回未知的 incomplete 原因")
    truncated = reason == "max_output_tokens"
    blocks = []
    for item in value(response, "output", []) or []:
        kind = value(item, "type")
        if kind == "reasoning":
            blocks.append({"type": "responses_item", "item": _dump(item)})
        elif kind == "message":
            for part in value(item, "content", []) or []:
                if value(part, "type") == "output_text":
                    blocks.append({"type": "text", "text": value(part, "text", "")})
                elif value(part, "type") == "refusal":
                    blocks.append({"type": "text", "text": value(part, "refusal", "")})
        elif kind == "function_call" and not truncated:
            # Replay the provider's item, including its own id and status, alongside the tool result.
            blocks.append({"type": "tool_use", "id": value(item, "call_id"),
                           "name": value(item, "name"), "input": _arguments(value(item, "arguments")),
                           "responses_item": _dump(item)})
        elif kind != "function_call":
            raise ValueError(f"Responses 暂不支持的输出类型：{kind}")
    if reason == "content_filter" and not any(b["type"] == "text" for b in blocks):
        blocks.append({"type": "text", "text": "模型响应被内容过滤，未返回可显示内容。"})
    stop = "max_tokens" if truncated else ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")
    if stop == "end_turn" and not any(b["type"] == "text" and (b["text"] or "").strip() for b in blocks):
        raise EmptyResponsesOutputError("Responses 未返回可见文本或工具调用。")
    usage = value(response, "usage")
    return ModelResponse(blocks, stop, value(usage, "input_tokens", 0) or 0,
                         value(usage, "output_tokens", 0) or 0, is_complete=status == "completed")
