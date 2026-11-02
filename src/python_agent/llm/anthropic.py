"""Anthropic 协议适配：认证和 SDK 内容块只在此处处理。"""

from ..core.models import ModelResponse, block_type, block_value


def create_client(settings):
    from anthropic import Anthropic
    credential = {"api_key": settings.api_key} if settings.api_key else {"auth_token": settings.auth_token}
    return Anthropic(**credential, base_url=settings.base_url, timeout=settings.api_timeout, max_retries=0)


def normalize_block(block):
    if isinstance(block, dict):
        return dict(block)
    if hasattr(block, "model_dump"):
        return block.model_dump(mode="json")
    kind = block_type(block)
    if kind == "tool_use":
        return {"type": kind, "id": block_value(block, "id"), "name": block_value(block, "name"), "input": block_value(block, "input", {})}
    return {"type": kind, "text": block_value(block, "text", "")}


class AnthropicModel:
    def __init__(self, client, model_name):
        self.client = client
        self.model_name = model_name

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        request = {"model": model or self.model_name, "messages": messages, "max_tokens": max_tokens}
        if system:
            request["system"] = system
        if tools:
            request["tools"] = tools
        response = self.client.messages.create(**request)
        usage = getattr(response, "usage", None)
        return ModelResponse(
            content=[normalize_block(block) for block in response.content],
            stop_reason=getattr(response, "stop_reason", "end_turn"),
            input_tokens=block_value(usage, "input_tokens", 0) or 0,
            output_tokens=block_value(usage, "output_tokens", 0) or 0,
        )
