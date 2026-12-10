"""JSONL 追加账本；读写共用跨进程文件锁，不保存模型正文和凭据。"""

import json

from ...infrastructure.agent_home import checked_path
from ...infrastructure.locking import file_lock


class UsageStore:
    def __init__(self, root, *, storage=None, read_only=False):
        self._directory, self.storage = root / ".usage", storage
        self.read_only = read_only

    @property
    def path(self):
        root = self.storage.read_dir("usage") if self.storage else self._directory
        return root / "requests.jsonl" if root is not None else None

    @property
    def lock_path(self):
        path = self.path
        return path.with_suffix(".lock") if path is not None else None

    def append(self, record):
        path = self.storage.write_dir("usage") / "requests.jsonl" if self.storage else self.path
        lock = path.with_suffix(".lock")
        if self.storage:
            checked_path(path)
            checked_path(lock)
        with file_lock(lock):
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read(self):
        path = self.path
        if path is None:
            return []
        lock = path.with_suffix(".lock")
        if self.storage:
            checked_path(path)
            checked_path(lock)
        if not path.exists():
            return []
        with file_lock(lock, create=not self.read_only):
            with path.open(encoding="utf-8") as handle:
                # 损坏行明确报错，避免静默丢账。
                return [json.loads(line) for line in handle if line.strip()]
