"""共享数据结构：在组件边界传递数据，不携带全局运行状态。"""

from dataclasses import dataclass, field
from typing import Any


def block_value(block: Any, name: str, default=None):
    return block.get(name, default) if isinstance(block, dict) else getattr(block, name, default)


def block_type(block: Any) -> str | None:
    return block_value(block, "type")


def extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(str(block_value(block, "text", "")) for block in content or [] if block_type(block) == "text")


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict

    @classmethod
    def from_block(cls, block):
        return cls(block_value(block, "id"), block_value(block, "name"), block_value(block, "input", {}))


@dataclass
class ModelResponse:
    content: list[dict]
    stop_reason: str = "end_turn"
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def tool_calls(self) -> list[ToolCall]:
        return [ToolCall.from_block(block) for block in self.content if block_type(block) == "tool_use"]

    @property
    def text(self) -> str:
        return extract_text(self.content)


@dataclass(frozen=True)
class TurnResult:
    text: str
    status: str
    reason: str = ""


@dataclass
class SessionState:
    messages: list[dict] = field(default_factory=list)
    active_request: str = "(no active request)"
    total_tokens: int = 0
    rounds_since_todo: int = 0
