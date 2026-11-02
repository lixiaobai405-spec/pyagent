"""机制只依赖此接口，不直接依赖 Anthropic SDK。"""

from typing import Protocol
from ..core.models import ModelResponse


class ModelClient(Protocol):
    def complete(self, messages: list[dict], *, system: str = "", tools: list[dict] | None = None,
                 max_tokens: int = 8000, model: str | None = None) -> ModelResponse: ...
