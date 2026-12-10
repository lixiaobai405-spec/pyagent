"""Anthropic 协议适配：认证和 SDK 内容块只在此处处理。"""

from ..config import ConfigError
from ..core.models import ModelResponse, block_type, block_value
from .attachment_input import assert_resolved_attachments
from .headers import named_model_headers


def create_client(settings):
    from anthropic import Anthropic
    credential = {"api_key": settings.api_key} if settings.api_key else {"auth_token": settings.auth_token}
    options = {"base_url": settings.base_url, "timeout": settings.api_timeout, "max_retries": 0}
    if settings.named_model:
        from anthropic import omit

        options["default_headers"] = named_model_headers(
            "ANTHROPIC_CUSTOM_HEADERS", settings.api_key or settings.auth_token, omit)
    if not settings.named_model and settings.proxy_url is None:
        return Anthropic(**credential, **options)

    from anthropic import DefaultHttpxClient
    from httpx2 import HTTPTransport, InvalidURL

    # Supplying a transport bypasses the SDK's own environment-proxy mounts.
    try:
        transport = HTTPTransport(proxy=settings.proxy_url, trust_env=False)
    except (InvalidURL, ValueError):
        raise ConfigError("模型代理配置无效。请检查 models.toml 中的 proxy_url。") from None
    try:
        client = DefaultHttpxClient(transport=transport, trust_env=False)
    except BaseException:
        transport.close()
        raise
    try:
        return Anthropic(**credential, **options, http_client=client)
    except BaseException:
        client.close()
        raise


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
    def __init__(self, client, model_name, recorder=None):
        self.client = client
        self.model_name = model_name
        self.recorder = recorder

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        assert_resolved_attachments(messages)
        request = {"model": model or self.model_name, "messages": messages, "max_tokens": max_tokens}
        if system:
            request["system"] = system
        if tools:
            request["tools"] = tools
        call = lambda: self.client.messages.create(**request)
        response = (self.recorder.request(call, "anthropic", request["model"], payload=request)
                    if self.recorder else call())
        usage = getattr(response, "usage", None)
        return ModelResponse(
            content=[normalize_block(block) for block in response.content],
            stop_reason=getattr(response, "stop_reason", "end_turn"),
            input_tokens=block_value(usage, "input_tokens", 0) or 0,
            output_tokens=block_value(usage, "output_tokens", 0) or 0,
        )
