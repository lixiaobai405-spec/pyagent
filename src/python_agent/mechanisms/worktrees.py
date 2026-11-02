"""绑定任务的 Git worktree；移除 checkout 始终保留分支。"""
import re
import subprocess
from pathlib import Path

from ..tools.base import Tool, object_schema


def validate_worktree_name(name: str) -> str | None:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name) or ".." in name:
        return "worktree name must be 1-64 safe letters, digits, dots, underscores, or dashes"
    return None


class WorktreeService:
    def __init__(self, root: Path, tasks, background_busy=None):
        self.root = Path(root).resolve()
        self.tasks = tasks
        self.directory = self.root / ".worktrees"
        self.background_busy = background_busy or (lambda path: False)
        tasks.assignment_validator = self.task_cwd

    def _path(self, name):
        error = validate_worktree_name(name)
        if error:
            raise ValueError(error)
        path = (self.directory / name).resolve()
        if not self.directory.resolve().is_relative_to(self.root) or not path.is_relative_to(self.directory.resolve()) or path == self.directory.resolve():
            raise ValueError("Worktree path escapes directory")
        return path

    def _git(self, args, cwd=None):
        try:
            result = subprocess.run(["git", *args], cwd=cwd or self.root, capture_output=True, text=True, errors="replace", timeout=30)
            return result.returncode == 0, (result.stdout + result.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"{type(exc).__name__}: {exc}"

    def _registry(self):
        ok, output = self._git(["worktree", "list", "--porcelain"])
        if not ok:
            raise ValueError(f"cannot read Git worktree registry: {output}")
        entries, current = {}, {}
        for line in output.splitlines() + [""]:
            if not line:
                if current.get("worktree"):
                    entries[Path(current["worktree"]).resolve()] = current
                current = {}
            else:
                key, _, value = line.partition(" ")
                current[key] = value
        return entries

    def _registered(self, name):
        path = self._path(name)
        entry = self._registry().get(path)
        if not entry or not path.is_dir():
            raise ValueError(f"worktree '{name}' is missing or is not registered with Git")
        if entry.get("branch") != f"refs/heads/wt/{name}":
            raise ValueError(f"worktree '{name}' is not registered on expected branch 'wt/{name}'")
        return path

    def task_cwd(self, task) -> Path:
        return self._registered(task.worktree) if task.worktree else self.root

    def cwd_for_owner(self, owner: str) -> Path:
        with self.tasks.store.lock():
            assignment = self.tasks.assignments.get(owner)
            task = self.tasks.owner_task(owner)
            if not assignment and task:
                assignment = {"task_id": task.id, "cwd": self.task_cwd(task)}
                self.tasks.assignments[owner] = assignment
            if not assignment:
                return self.root
            task = self.tasks.load_task(assignment["task_id"])
            if task.owner != owner or task.status not in {"in_progress", "completed"}:
                raise ValueError(f"Assignment for {owner} is no longer active")
            path = self.task_cwd(task)
            if path != Path(assignment["cwd"]).resolve():
                raise ValueError(f"Assignment cwd changed for task {task.id}")
            return path

    def create_worktree(self, name: str, task_id: str) -> str:
        try:
            path = self._path(name)
            with self.tasks.store.lock():
                task = self.tasks.load_task(task_id)
                if task.status != "pending" or task.owner:
                    return f"Error: Task {task_id} must be pending and unowned"
                if task.worktree:
                    return f"Error: Task {task_id} already uses worktree '{task.worktree}'"
                if any(t.worktree == name for t in self.tasks.list_tasks()):
                    return f"Error: Worktree '{name}' is already bound to another task"
                if path.exists():
                    return f"Error: Worktree path already exists: {path}"
                ok, root = self._git(["rev-parse", "--show-toplevel"])
                if not ok or Path(root).resolve() != self.root:
                    return "Error: Working directory must be the root of a Git repository"
                branch = f"wt/{name}"
                ok, result = self._git(["check-ref-format", "--branch", branch])
                if not ok:
                    return f"Error: Invalid worktree branch: {result}"
                exists, _ = self._git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"])
                if exists or path in self._registry():
                    return "Error: Worktree branch or registration already exists"
                self.directory.mkdir(parents=True, exist_ok=True)
                ok, result = self._git(["worktree", "add", "-b", branch, str(path), "HEAD"])
                if not ok:
                    # Failed Git commands can leave objects; never delete possible user work.
                    return f"Git error: {result}. Task remains unbound; inspect '{path}' and '{branch}' for partial artifacts. No Git data was deleted."
                task.worktree = name
                try:
                    self.tasks.store.save(task)
                except Exception as exc:
                    return f"Partial success: Worktree '{name}' created at {path}, but task binding failed: {exc}. Git data retained for manual recovery."
                return f"Worktree '{name}' created at {path} for task {task_id}"
        except (ValueError, FileNotFoundError) as exc:
            return f"Error: {exc}"

    def remove_worktree(self, name: str, discard_changes: bool = False) -> str:
        try:
            with self.tasks.store.lock():
                path = self._registered(name)
                bound = [task for task in self.tasks.list_tasks() if task.worktree == name]
                if not bound:
                    return f"Error: Worktree '{name}' is not bound to a task"
                if any(task.status != "completed" for task in bound):
                    return f"Error: Worktree '{name}' is bound to active task; complete it before removal"
                if any(Path(a["cwd"]).resolve() == path for a in self.tasks.assignments.values()):
                    return f"Error: Worktree '{name}' is still in use; wait for the turn to end"
                if self.background_busy(path):
                    return f"Error: Worktree '{name}' has a running background command"
                ok, status = self._git(["status", "--porcelain", "--ignored"], path)
                if not ok:
                    return f"Error: Cannot verify worktree status: {status}"
                if status and not discard_changes:
                    return f"Error: Worktree '{name}' has uncommitted change(s); preserve or discard them manually"
                args = ["worktree", "remove", *( ["--force"] if discard_changes else []), str(path)]
                ok, result = self._git(args)
                if not ok:
                    return f"Git error: {result}"
                try:
                    for task in bound:
                        task.worktree = None
                        self.tasks.store.save(task)
                except Exception as exc:
                    return f"Partial success: Worktree removed, branch retained, but task unbinding failed: {exc}"
                return f"Worktree '{name}' removed; branch 'wt/{name}' retained"
        except (ValueError, FileNotFoundError) as exc:
            return f"Error: {exc}"

    def tools(self):
        string = {"type": "string"}
        return [
            Tool("create_worktree", "Create a task-bound Git worktree.", object_schema({"name": string, "task_id": string}, ["name", "task_id"]), self.create_worktree),
        ]
