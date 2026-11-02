"""协议注册表：静态字典 + 普通导入，不做动态模块查找。"""

from dataclasses import dataclass
from typing import Callable

from ..config import ConfigError, Settings
from .anthropic import AnthropicModel, create_client as create_anthropic_client
from .client import ModelClient
from .openai import OpenAIModel, create_client as create_openai_client


@dataclass(frozen=True)
class Provider:
    create_client: Callable[[Settings], object]
    create_model: Callable[[object, Settings], ModelClient]


PROVIDERS = {
    "anthropic": Provider(create_anthropic_client,
                          lambda client, settings: AnthropicModel(client, settings.model)),
    "openai": Provider(create_openai_client,
                       lambda client, settings: OpenAIModel(client, settings.model, settings.keep_reasoning)),
}


def provider_for(settings) -> Provider:
    try:
        return PROVIDERS[settings.protocol]
    except KeyError as exc:
        raise ConfigError("MODEL_PROTOCOL 只能是 anthropic 或 openai") from exc
