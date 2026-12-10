"""Append and read independent per-turn JSONL journals."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from math import isfinite
import re
import time

from ...infrastructure.agent_home import checked_path
from ...infrastructure.locking import file_lock


RUN_ID = re.compile(r"[a-f0-9]{32}")
EVENT_FIELDS = {
    "run_start": {"source": str},
    "run_end": {"status": str, "elapsed": (int, float)},
    "tool_start": {"step": int, "tool": str, "target": str},
    "tool_end": {"step": int, "status": str, "elapsed": (int, float)},
    "approval": {"step": int, "status": str},
    "process_start": {"step": int, "cwd": str},
    "background_start": {"step": int, "task_id": str},
    "tool_output": {"step": int, "stream": str, "text": str},
    "output_truncated": {"step": int, "limit": int, "lines": int},
    "request_start": {"request": int, "category": str, "name": str, "purpose": str},
    "request_end": {"request": int, "status": str, "elapsed": (int, float)},
}


def _is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


class TraceUnavailable(ValueError):
    """The selected trace has no readable journal."""


class _TraceReader:
    def __init__(self, handle, run_id):
        self.handle, self.run_id = handle, run_id

    def _events(self, kind=None):
        self.handle.seek(0)
        event_literal = f'"{kind}"' if kind is not None else None
        for line in self.handle:
            # Metadata queries need only the named event. Also accept JSON escapes in imported logs.
            if event_literal is not None and event_literal not in line and "\\u" not in line:
                continue
            try:
                event = json.loads(line)
                if (not isinstance(event, dict) or event.get("schema_version") != 1
                        or event.get("run_id") != self.run_id or not isinstance(event.get("time"), str)
                        or not isinstance(event.get("event"), str)):
                    raise ValueError
                if kind is not None and event["event"] != kind:
                    continue
                fields = EVENT_FIELDS.get(event["event"], {})
                if any(not isinstance(event.get(name), kind) for name, kind in fields.items()):
                    raise ValueError
                if "elapsed" in fields and not isfinite(event["elapsed"]):
                    raise ValueError
                if event.get("parent") is not None and not isinstance(event["parent"], int):
                    raise ValueError
            except (ValueError, OverflowError, RecursionError):
                yield None
            else:
                yield event

    def start(self):
        return next((event for event in self._events("run_start") if event is not None), None)

    def iter_events(self):
        yield from self._events()

    def end(self):
        last = None
        for event in self._events("run_end"):
            if event is not None:
                last = event
        return last

    def read(self):
        events, skipped = [], 0
        for event in self.iter_events():
            if event is None:
                skipped += 1
            else:
                events.append(event)
        return events, skipped


class TraceStore:
    def __init__(self, root, *, storage=None):
        self._root, self.storage = root / ".traces", storage

    @property
    def root(self):
        return self.storage.read_dir("traces") if self.storage else self._root

    def _path(self, run_id, *, writing=False):
        if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
            raise ValueError("执行记录 ID 格式无效。")
        root = self.storage.write_dir("traces") if writing and self.storage else self.root
        if root is None:
            raise TraceUnavailable("找不到该执行记录。")
        path = root / f"{run_id}.jsonl"
        if self.storage:
            checked_path(path)
            checked_path(path.with_suffix(".lock"))
        elif any(_is_link(candidate) for candidate in (root, path, path.with_suffix(".lock"))):
            raise ValueError("执行记录目录或文件不能是链接。")
        return path

    def append(self, run_id, events, *, bounded=False):
        path = self._path(run_id, writing=True)
        for attempt in range(6):
            try:
                with file_lock(path.with_suffix(".lock"), blocking=not bounded):
                    with path.open("a", encoding="utf-8") as handle:
                        for event in events:
                            record = {"schema_version": 1, "run_id": run_id,
                                      "time": datetime.now(timezone.utc).isoformat(), **event}
                            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    return
            except BlockingIOError:
                if attempt == 5:
                    raise
                time.sleep(0.01)

    def save_payload(self, run_id, request, payload):
        journal = self._path(run_id, writing=True)
        directory = journal.with_suffix(".requests")
        if _is_link(directory):
            raise ValueError("请求诊断目录不能是链接。")
        directory.mkdir(exist_ok=True, mode=0o700)
        path = directory / f"{request:08d}.json"
        if self.storage:
            checked_path(path)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        return f"{directory.name}/{path.name}"

    def run_ids(self):
        root = self.root
        if root is None:
            return
        if _is_link(root):
            raise ValueError("执行记录目录不能是链接。")
        for path in root.glob("*.jsonl"):
            if RUN_ID.fullmatch(path.stem):
                yield path.stem

    def recent(self, limit=15):
        entries = []
        for run_id in self.run_ids():
            try:
                path = self._path(run_id)
                entries.append((path.stat().st_mtime_ns, run_id))
            except (FileNotFoundError, ValueError):
                continue
        return [run_id for _, run_id in sorted(entries, reverse=True)[:limit]]

    @contextmanager
    def reader(self, run_id, *, read_only=False):
        path = self._path(run_id)
        if not path.is_file() or path.is_symlink():
            raise TraceUnavailable("找不到该执行记录。")
        with file_lock(path.with_suffix(".lock"), create=not read_only):
            with path.open(encoding="utf-8", errors="replace") as handle:
                yield _TraceReader(handle, run_id)

    def read(self, run_id):
        with self.reader(run_id) as reader:
            return reader.read()
