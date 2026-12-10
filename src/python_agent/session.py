"""稳定的公开会话入口；实际实现位于 core/session.py。"""

from dataclasses import replace
from typing import Callable

from .bootstrap import create_components
from .core.events import HandoffBlocked
from .core.session import AgentSession as CoreSession
from .core.models import TurnResult
from .infrastructure.agent_home import StorageError
from .mechanisms.context.rebuild import ContextSettings
from .mechanisms.attachment_store import AttachmentStore
from .mechanisms.conversations import ConversationStore
from .mechanisms.trace.conversation import SessionTraceHistory


class AgentSession(CoreSession):
    def __init__(self, settings, *, client=None, model=None, evaluator=None,
                 trace_enabled=False, trace_display=False, trace_actions=False, storage=None, managed_writer=None,
                 console=None):
        snapshot, session_trace, recent_requests = None, None, []
        if managed_writer is not None:
            entry = storage.workspace_entry() if storage is not None else None
            if entry is None or entry.id != managed_writer.workspace_id:
                raise StorageError("会话与当前工作区不匹配。")
            snapshot = managed_writer.resume()
            conversation_store = ConversationStore(storage.home)
            session_trace = SessionTraceHistory(conversation_store, entry, snapshot.meta.id)
        self.conversation = snapshot.meta if snapshot is not None else None
        self.session_trace = session_trace
        self.baseline = snapshot.baseline if snapshot is not None else None
        if self.baseline is not None and self.baseline.memory_enabled is False:
            settings = replace(settings, enable_memory=False)
        if snapshot is not None and settings.enable_memory:
            if self.baseline is not None:
                recent_requests.extend(item.question for item in self.baseline.entries[-2:])
            if snapshot.meta.history_bytes:
                try:
                    turns = conversation_store.history(entry.id, snapshot.meta.id)
                except StorageError:
                    turns = []  # The committed continuation context can still be used.
                recent_requests.extend(item["question"] for item in turns[-2:])
        attachments = AttachmentStore(managed_writer.attachment_directory if managed_writer is not None else None)
        components = create_components(settings, client=client, model=model, evaluator=evaluator,
                                       trace_enabled=trace_enabled, trace_display=trace_display,
                                       trace_actions=trace_actions, storage=storage, session_trace=session_trace,
                                       console=console, attachment_store=attachments)
        components.loop.prompts.context_settings = snapshot.context_settings if snapshot is not None else ContextSettings()
        super().__init__(components,
                         managed_writer=managed_writer, initial_messages=snapshot.messages if snapshot else None,
                         recent_requests=recent_requests, attachment_store=attachments)

    @property
    def context_settings(self) -> ContextSettings:
        return self.components.loop.prompts.context_settings

    def update_context_settings(self, update: Callable[[ContextSettings], ContextSettings]) -> ContextSettings:
        """Persist and apply a settings update at a session turn boundary."""
        with self._lock:
            if self.closed:
                raise RuntimeError("Session is closed")
            if self._handoff is not None:
                raise HandoffBlocked("当前会话正在交接。")
            current = self.context_settings
            settings = update(current)
            if not isinstance(settings, ContextSettings):
                raise ValueError("会话上下文设置格式无效。")
            if self._managed_writer is not None:
                if settings != current:
                    self._managed_writer.save_context_settings(settings)
            elif settings.excluded_memory_ids:
                raise ValueError("临时会话只支持补充说明。记忆排除需要已保存会话。")
            self.components.loop.prompts.context_settings = settings
            return settings


__all__ = ("AgentSession", "TurnResult")
