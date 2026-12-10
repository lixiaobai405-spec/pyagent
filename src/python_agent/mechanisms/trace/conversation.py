"""Locate a saved conversation's own execution records using committed history and trace starts."""

from datetime import datetime, timezone

from ...infrastructure.agent_home import RegisteredWorkspaceReader, StorageError
from ..usage import UsageService, UsageStore
from .history import TraceHistory, display_time
from .privacy import visible_text
from .runtime import status_label
from .store import RUN_ID, TraceStore, TraceUnavailable


NOT_FOUND = "在该会话中找不到该轮次。"
UNAVAILABLE = "无可用追踪"


def _positive_number(value, error):
    if not value.isascii() or not value.isdecimal():
        raise ValueError(error)
    try:
        number = int(value.lstrip("0") or "0")
    except ValueError:
        raise ValueError(error) from None
    if number < 1:
        raise ValueError(error)
    return number


def _utc_time(value):
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is not None:
            return timestamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    return datetime.min.replace(tzinfo=timezone.utc)


class SessionTraceHistory:
    def __init__(self, conversations, entry, conversation_id):
        self.conversations = conversations
        self.workspace_id, self.conversation_id = entry.id, conversation_id
        storage = RegisteredWorkspaceReader(conversations.home, entry)
        self.store = TraceStore(entry.root, storage=storage)
        self.history = TraceHistory(self.store, UsageService(UsageStore(entry.root, storage=storage, read_only=True)))

    def _owns(self, start, committed):
        if start is None or "conversation_id" not in start:
            return committed
        return start["source"] == "user" and start["conversation_id"] == self.conversation_id

    def committed_turns(self):
        return self.conversations.history(self.workspace_id, self.conversation_id)

    def query(self, args=()):
        rows = self.committed_turns()
        committed = {}
        for number, row in enumerate(rows, 1):
            committed.setdefault(row["turn_id"], (number, row["time"]))
        try:
            if not args:
                return visible_text(self._list(committed))
            selector, *steps = args
            if len(steps) > 1:
                raise ValueError("每次只能查询一个工具步骤。")
            run_id = selector.lower()
            if not RUN_ID.fullmatch(run_id):
                number = _positive_number(selector, "请输入正整数轮次编号或完整轮次 ID。")
                if number > len(rows):
                    raise ValueError(NOT_FOUND)
                run_id = rows[number - 1]["turn_id"]
            step = _positive_number(steps[0], "请输入正整数工具步骤号。") if steps else None
            return visible_text(self._detail(run_id, run_id in committed, step))
        except OSError:
            raise ValueError("读取执行记录失败。请检查会话所属工作区的执行记录目录和访问权限。") from None
        except (TypeError, KeyError, AttributeError):
            raise ValueError("执行记录格式不完整。") from None

    def _list(self, committed):
        try:
            run_ids = set(self.store.run_ids())
        except (OSError, StorageError):
            if not committed:
                raise
            run_ids = set()
        entries = []
        for run_id in committed.keys() | run_ids:
            number, stamp = committed.get(run_id, (None, "?"))
            status = None
            try:
                with self.store.reader(run_id, read_only=True) as reader:
                    start = reader.start()
                    if self._owns(start, number is not None):
                        if start is not None:
                            stamp = start["time"]
                        end = reader.end() or {}
                        status = status_label(end.get("status", "interrupted"))
            except (OSError, StorageError, TraceUnavailable):
                pass
            if status is None:
                if number is None:
                    continue
                status = UNAVAILABLE
            label = f"第 {number} 轮" if number is not None else "未保存到聊天"
            line = f"{label} | {run_id} | {display_time(stamp)} | {status}"
            entries.append((_utc_time(stamp), run_id, line))
        return "\n".join(line for _, _, line in sorted(entries, reverse=True)) or "该会话没有执行记录。"

    def read_run(self, run_id, *, committed, collect=None):
        """Read events with the same ownership check as the text query."""
        try:
            with self.store.reader(run_id, read_only=True) as reader:
                if not self._owns(reader.start(), committed):
                    raise ValueError(NOT_FOUND)
                return reader.read() if collect is None else collect(reader.iter_events())
        except (OSError, StorageError, TraceUnavailable):
            if committed:
                return None
            raise ValueError(NOT_FOUND) from None

    def _detail(self, run_id, committed, step):
        record = self.read_run(run_id, committed=committed)
        if record is None:
            return f"{run_id} | {UNAVAILABLE}"
        return self.history.render_run(run_id, *record, step=step)
