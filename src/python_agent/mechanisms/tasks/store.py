"""兼容 .tasks/task_*.json 的原子持久化和可重入进程锁。"""
import json
import os
import re
import threading
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from ...infrastructure.locking import lock_file, unlock_file
from .models import Task


class TaskStore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.directory = self.root / ".tasks"
        self._mutex = threading.RLock()
        self._state = threading.local()

    def path(self, task_id: str) -> Path:
        if not isinstance(task_id, str) or not re.fullmatch(r"task_[0-9a-f]{8}", task_id):
            raise ValueError(f"Invalid task ID: {task_id!r}")
        path = (self.directory / f"{task_id}.json").resolve()
        if not self.directory.resolve().is_relative_to(self.root) or not path.is_relative_to(self.directory.resolve()):
            raise ValueError("Tasks directory escapes workspace")
        return path

    @contextmanager
    def lock(self):
        with self._mutex:
            depth = getattr(self._state, "depth", 0)
            if depth == 0:
                self.path("task_00000000")  # Validate before creating anything.
                self.directory.mkdir(parents=True, exist_ok=True)
                handle = (self.directory / ".lock").open("a+", encoding="utf-8")
                try:
                    lock_file(handle)
                except BaseException:
                    handle.close()
                    raise
                self._state.handle = handle
            self._state.depth = depth + 1
            try:
                yield
            finally:
                self._state.depth -= 1
                if self._state.depth == 0:
                    handle = self._state.handle
                    try:
                        unlock_file(handle)
                    finally:
                        handle.close()
                        del self._state.handle

    def load(self, task_id: str) -> Task:
        task = Task(**json.loads(self.path(task_id).read_text(encoding="utf-8")))
        if task.id != task_id or task.status not in {"pending", "in_progress", "completed"}:
            raise ValueError(f"Invalid task file: {task_id}")
        return task

    def save(self, task: Task):
        with self.lock():
            path = self.path(task.id)
            temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                temporary.write_text(json.dumps(asdict(task), indent=2), encoding="utf-8")
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)

    def list(self) -> list[Task]:
        self.path("task_00000000")
        return [self.load(path.stem) for path in sorted(self.directory.glob("task_*.json"))]
