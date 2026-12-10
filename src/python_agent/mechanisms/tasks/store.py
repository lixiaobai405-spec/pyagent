"""兼容 .tasks/task_*.json 的原子持久化和可重入进程锁。"""
import json
import re
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
from pathlib import Path

from ...infrastructure.agent_home import atomic_json, checked_path
from ...infrastructure.locking import file_lock
from .models import Task


def _task_filename(task_id: str) -> str:
    if not isinstance(task_id, str) or not re.fullmatch(r"task_[0-9a-f]{8}", task_id):
        raise ValueError(f"Invalid task ID: {task_id!r}")
    return f"{task_id}.json"


class TaskStore:
    def __init__(self, root: Path, *, storage=None):
        self.root = Path(root).resolve()
        self._directory, self.storage = self.root / ".tasks", storage
        self._mutex = threading.RLock()
        self._state = threading.local()

    @property
    def directory(self):
        transaction = getattr(self._state, "directories", ())
        if transaction:
            return transaction[-1]
        return self.storage.read_dir("tasks") if self.storage else self._directory

    def path(self, task_id: str) -> Path:
        filename = _task_filename(task_id)
        directory = self.directory
        if directory is None:
            raise FileNotFoundError(f"Task not found: {task_id}")
        path = directory / filename
        if self.storage:
            return checked_path(path)
        path = path.resolve()
        if not directory.resolve().is_relative_to(self.root) or not path.is_relative_to(directory.resolve()):
            raise ValueError("Tasks directory escapes workspace")
        return path

    @contextmanager
    def lock(self, *, create=False):
        with self._mutex:
            transaction = getattr(self._state, "directories", None)
            if transaction and transaction[-1] is not None:
                yield
                return
            if transaction is None:
                transaction = self._state.directories = []
            if self.storage:
                directory = self.storage.write_dir("tasks") if create else self.directory
                if directory is not None and directory.exists():
                    guard = file_lock(checked_path(directory / ".lock"))
                else:
                    # Freeze an empty view so this transaction cannot observe newly
                    # created tasks before it has acquired the process lock.
                    directory, guard = None, nullcontext()
            else:
                self.path("task_00000000")  # Validate before creating anything.
                directory = self._directory
                guard = file_lock(directory / ".lock")
            with guard:
                transaction.append(directory)
                try:
                    yield
                finally:
                    transaction.pop()

    def load(self, task_id: str) -> Task:
        task = Task(**json.loads(self.path(task_id).read_text(encoding="utf-8")))
        if task.id != task_id or task.status not in {"pending", "in_progress", "completed"}:
            raise ValueError(f"Invalid task file: {task_id}")
        return task

    def save(self, task: Task):
        _task_filename(task.id)
        with self.lock(create=True):
            atomic_json(self.path(task.id), asdict(task))

    def list(self) -> list[Task]:
        directory = self.directory
        if directory is None:
            return []
        if not self.storage:
            self.path("task_00000000")
        return [self.load(path.stem) for path in sorted(directory.glob("task_*.json"))]
