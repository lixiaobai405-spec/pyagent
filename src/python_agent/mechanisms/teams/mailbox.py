"""JSONL 邮箱；条件变量唤醒本进程，文件锁保护多个进程。"""
import json
import re
import threading
import time
from pathlib import Path

from ...infrastructure.locking import file_lock


def is_valid_agent_name(name):
    return isinstance(name, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name))


class MessageBus:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.directory = self.root / ".mailboxes"
        self._changed = threading.Condition(threading.RLock())

    def _path(self, agent):
        if not is_valid_agent_name(agent):
            raise ValueError(f"Invalid mailbox recipient: {agent!r}")
        path = (self.directory / f"{agent}.jsonl").resolve()
        if not self.directory.resolve().is_relative_to(self.root) or not path.is_relative_to(self.directory.resolve()):
            raise ValueError("Mailbox path escapes directory")
        return path

    def send(self, from_agent, to_agent, content, msg_type="message", metadata=None):
        path = self._path(to_agent)
        if not is_valid_agent_name(from_agent):
            raise ValueError(f"Invalid sender: {from_agent!r}")
        message = {"from": from_agent, "to": to_agent, "content": content, "type": msg_type,
                   "ts": time.time(), "metadata": metadata or {}}
        with self._changed:
            with file_lock(self.directory / ".lock"):
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(message, ensure_ascii=True) + "\n")
            self._changed.notify_all()

    def read_inbox(self, agent) -> list[dict]:
        path = self._path(agent)
        with self._changed:
            if not path.exists():
                return []
            with file_lock(self.directory / ".lock"):
                if not path.exists():
                    return []
                messages = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
                path.unlink()
                return messages

    def peek(self, agent) -> bool:
        path = self._path(agent)
        with self._changed:
            return path.exists() and path.stat().st_size > 0

    def wait(self, agent, timeout=None) -> list[dict]:
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._changed:
            while not self.peek(agent):
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return []
                self._changed.wait(min(0.2, remaining) if remaining is not None else 0.2)
            return self.read_inbox(agent)

    wait_for_messages = wait
