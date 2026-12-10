"""共享数据结构：在组件边界传递数据，不携带全局运行状态。"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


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


class ShellApprovalUnavailable(str):
    """A Shell result that cannot be resolved through this turn's approval channel."""

    def __new__(cls, reason):
        return super().__new__(cls, f"Permission denied: approval_unavailable. {reason} The command was not started.")


@dataclass
class ModelResponse:
    content: list[dict]
    stop_reason: str = "end_turn"
    input_tokens: int = 0
    output_tokens: int = 0
    is_complete: bool = True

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
    display_text: str | None = None
    final_text: str | None = None


class ProjectOverviewSnapshot(Protocol):
    @property
    def root(self) -> Path: ...

    @property
    def text(self) -> str: ...


@dataclass
class ProjectOverviewState:
    """Keep the last successful scan available for comparison after invalidation."""

    last_successful: ProjectOverviewSnapshot | None = None
    active: bool = False

    def accept(self, overview: ProjectOverviewSnapshot) -> None:
        self.last_successful, self.active = overview, True

    def invalidate(self) -> None:
        self.active = False

    def current_for(self, root: Path) -> ProjectOverviewSnapshot | None:
        overview = self.last_successful
        if not self.active or overview is None:
            return None
        try:
            directory = root.resolve(strict=True)
            if directory == overview.root and directory.is_dir():
                return overview
        except (OSError, RuntimeError, ValueError):
            pass
        self.invalidate()
        return None


@dataclass
class SessionState:
    messages: list[dict] = field(default_factory=list)
    active_request: str = "(no active request)"
    total_tokens: int = 0
    project_overview: ProjectOverviewState = field(default_factory=ProjectOverviewState)
