"""Portable question/answer material for a new conversation's starting point."""

from dataclasses import dataclass
import re

from ..memory.models import MEMORY_ID


@dataclass(frozen=True)
class ContextSettings:
    """Conversation-local instructions and exclusions for future requests."""

    note: str | None = None
    excluded_memory_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if self.note is not None and not isinstance(self.note, str):
            raise ValueError("会话补充说明必须是文本。")
        ids = self.excluded_memory_ids
        if not isinstance(ids, (list, tuple)) or any(
            not isinstance(memory_id, str) or not MEMORY_ID.fullmatch(memory_id) for memory_id in ids
        ):
            raise ValueError("会话记忆排除 ID 格式无效。")
        object.__setattr__(self, "excluded_memory_ids", tuple(dict.fromkeys(ids)))


@dataclass(frozen=True)
class ImportedQA:
    question: str
    answer: str
    source_session_id: str | None = None
    source_turn_id: str | None = None
    source_number: int | None = None
    attachment_names: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.question, str) or not isinstance(self.answer, str):
            raise ValueError("带入问答必须是文本。")
        for value in (self.source_session_id, self.source_turn_id):
            if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value)):
                raise ValueError("带入问答的来源 ID 格式无效。")
        if self.source_number is not None and (type(self.source_number) is not int or self.source_number < 1):
            raise ValueError("带入问答的来源轮次编号必须是正整数。")
        if not isinstance(self.attachment_names, (list, tuple)) or any(
                not isinstance(name, str) for name in self.attachment_names):
            raise ValueError("带入问答的来源附件名称格式无效。")
        object.__setattr__(self, "attachment_names", tuple(self.attachment_names))


@dataclass(frozen=True)
class RebuildBaseline:
    """A new conversation's starting material. A null memory setting inherits launch settings."""

    entries: tuple[ImportedQA, ...]
    note: str | None
    memory_enabled: bool | None
    excluded_memory_ids: tuple[str, ...] = ()

    def __post_init__(self):
        entries = tuple(self.entries)
        if any(not isinstance(entry, ImportedQA) for entry in entries):
            raise ValueError("重建起点的带入问答格式无效。")
        if self.memory_enabled is not None and type(self.memory_enabled) is not bool:
            raise ValueError("会话记忆设置无效。")
        object.__setattr__(self, "entries", entries)
        object.__setattr__(self, "excluded_memory_ids", self.context_settings.excluded_memory_ids)

    @property
    def context_settings(self) -> ContextSettings:
        return ContextSettings(self.note, self.excluded_memory_ids)

    def messages(self) -> list[dict[str, str]]:
        messages = []
        for entry in self.entries:
            messages.extend(({"role": "user", "content": entry.question},
                             {"role": "assistant", "content": entry.answer}))
        return messages
