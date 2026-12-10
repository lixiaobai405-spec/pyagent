"""任务状态机；团队审批和工作目录通过显式回调组合。"""
import secrets
from pathlib import Path

from .models import ClaimResult, Task
from .store import TaskStore


class TaskService:
    def __init__(self, store: TaskStore):
        self.store = store
        self.assignments: dict[str, dict] = {}
        self.assignment_versions: dict[str, int] = {}
        self.assignment_validator = lambda task: store.root
        self.completion_guard = lambda owner: None
        self.assignment_changed = lambda owner: None

    def create_task(self, subject: str, description: str = "") -> Task:
        if not subject.strip():
            raise ValueError("Task subject cannot be empty")
        with self.store.lock(create=True):
            while True:
                task = Task(f"task_{secrets.token_hex(4)}", subject.strip(), description, "pending", None, [])
                if not self.store.path(task.id).exists():
                    self.store.save(task)
                    return task

    def load_task(self, task_id: str) -> Task:
        return self.store.load(task_id)

    def list_tasks(self) -> list[Task]:
        return self.store.list()

    def update_task(self, task_id: str, addBlockedBy: list[str]) -> Task:
        if not isinstance(addBlockedBy, list):
            raise ValueError("addBlockedBy must be a list of task IDs")
        with self.store.lock():
            task = self.load_task(task_id)
            if task.status != "pending" or task.owner:
                raise ValueError("Dependencies require a pending and unowned task")
            for dependency in dict.fromkeys(addBlockedBy):
                pending, visited = [dependency], set()
                while pending:
                    current = pending.pop()
                    if current == task.id:
                        raise ValueError("Dependency cycle detected")
                    if current not in visited:
                        visited.add(current)
                        pending.extend(self.load_task(current).blockedBy)
                if dependency not in task.blockedBy:
                    task.blockedBy.append(dependency)
            self.store.save(task)
            return task

    def can_start(self, task_id: str) -> bool:
        task = self.load_task(task_id)
        try:
            return all(self.load_task(dep).status == "completed" for dep in task.blockedBy)
        except (ValueError, FileNotFoundError):
            return False

    def owner_task(self, owner: str) -> Task | None:
        return next((t for t in self.list_tasks() if t.owner == owner and t.status == "in_progress"), None)

    def _advance(self, owner: str):
        self.assignment_versions[owner] = self.assignment_versions.get(owner, 0) + 1
        self.assignment_changed(owner)

    def current_work_identity(self, owner: str) -> tuple[int, str | None]:
        with self.store.lock():
            return self.assignment_versions.get(owner, 0), self.assignments.get(owner, {}).get("task_id")

    def claim_task(self, task_id: str, owner: str = "agent") -> str:
        return self.claim_task_result(task_id, owner).message

    def claim_task_result(self, task_id: str, owner: str = "agent") -> ClaimResult:
        with self.store.lock():
            task = self.load_task(task_id)
            if task.status != "pending" or task.owner:
                held_id = task_id if task.owner == owner and task.status == "in_progress" else None
                return ClaimResult("error", task_id, f"Task {task_id} is {task.status}, cannot claim", held_id)
            assignment = self.assignments.get(owner)
            held = self.load_task(assignment["task_id"]) if assignment else self.owner_task(owner)
            if held is not None:
                return ClaimResult("error", task_id,
                                   f"Owner {owner} must finish the current task before claiming another task "
                                   f"(current: {held.id}, status: {held.status})", held.id)
            if not self.can_start(task_id):
                return ClaimResult("error", task_id, f"Blocked by: {task.blockedBy}")
            try:
                cwd = self.assignment_validator(task)
            except ValueError as exc:
                return ClaimResult("error", task_id, f"Cannot claim {task_id}: {exc}")
            task.owner, task.status = owner, "in_progress"
            self.store.save(task)
            self.assignments[owner] = {"task_id": task.id, "cwd": Path(cwd).resolve()}
            self._advance(owner)
            return ClaimResult("ok", task_id, f"Claimed {task.id} ({task.subject})")

    def complete_task(self, task_id: str, owner: str = "agent") -> str:
        with self.store.lock():
            task = self.load_task(task_id)
            if task.status != "in_progress" or task.owner != owner:
                return f"Task {task_id} is {task.status}, owned by {task.owner}; cannot complete"
            blocked = self.completion_guard(owner)
            if blocked:
                return f"Task {task_id} cannot complete: {blocked}"
            try:
                cwd = self.assignment_validator(task)
            except ValueError as exc:
                return f"Task {task_id} cannot complete: {exc}"
            assignment = self.assignments.get(owner)
            if not assignment:
                self.assignments[owner] = {"task_id": task.id, "cwd": Path(cwd).resolve()}
            task.status = "completed"
            self.store.save(task)
            return f"Completed {task.id} ({task.subject})"

    def release_completed_assignment(self, owner: str) -> bool:
        with self.store.lock():
            assignment = self.assignments.get(owner)
            if not assignment or self.load_task(assignment["task_id"]).status != "completed":
                return False
            self.assignments.pop(owner)
            self._advance(owner)
            return True

    def release_owner(self, owner: str):
        with self.store.lock():
            task = self.owner_task(owner)
            if task:
                task.status, task.owner = "pending", None
                self.store.save(task)
            self.assignments.pop(owner, None)
            self._advance(owner)

    def claim_next_task(self, owner: str) -> Task | None:
        for task in self.list_tasks():
            if task.status == "pending" and self.can_start(task.id):
                if self.claim_task_result(task.id, owner).status == "ok":
                    return self.load_task(task.id)
        return None
