"""所有 Git 操作只在 pytest 创建的独立临时仓库运行。"""
import subprocess

import pytest
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.tasks import TaskService, TaskStore
from python_agent.mechanisms.worktrees import WorktreeService, validate_worktree_name


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture(params=[False, True], ids=["direct", "centralized"])
def repository(tmp_path, request):
    workspace = tmp_path / "project"
    workspace.mkdir()
    git(workspace, "init")
    (workspace / "file.txt").write_text("baseline", encoding="utf-8")
    git(workspace, "add", "file.txt")
    git(workspace, "-c", "user.name=Offline Test", "-c", "user.email=offline@example.invalid", "commit", "-m", "baseline")
    storage = WorkspaceStorage(AgentHome(tmp_path / "central"), workspace) if request.param else None
    tasks = TaskService(TaskStore(workspace, storage=storage))
    return workspace, tasks, WorktreeService(workspace, tasks)


def test_registered_binding_lease_and_branch_retention(repository):
    root, tasks, service = repository
    task = tasks.create_task("work")
    assert "created" in service.create_worktree("demo", task.id)
    assert tasks.load_task(task.id).worktree == "demo"
    assert tasks.claim_task(task.id, "worker").startswith("Claimed ")
    path = service.cwd_for_owner("worker")
    assert path == (root / ".worktrees" / "demo").resolve()
    assert "active task" in service.remove_worktree("demo")
    assert tasks.complete_task(task.id, "worker").startswith("Completed ")
    assert "still in use" in service.remove_worktree("demo")
    assert tasks.release_completed_assignment("worker")
    (path / "file.txt").write_text("changed", encoding="utf-8")
    assert "uncommitted" in service.remove_worktree("demo")
    assert "retained" in service.remove_worktree("demo", discard_changes=True)
    assert not path.exists()
    assert git(root, "show-ref", "--verify", "refs/heads/wt/demo")
    assert tasks.load_task(task.id).worktree is None


def test_broken_registration_and_background_busy_fail_closed(repository):
    root, tasks, service = repository
    task = tasks.create_task("work")
    service.create_worktree("safe", task.id)
    path = root / ".worktrees" / "safe"
    git(path, "checkout", "--detach")
    assert "Cannot claim" in tasks.claim_task(task.id)
    git(path, "checkout", "wt/safe")
    tasks.claim_task(task.id)
    tasks.complete_task(task.id)
    tasks.release_completed_assignment("agent")
    service.background_busy = lambda cwd: True
    assert "running background" in service.remove_worktree("safe")
    assert path.exists()


def test_invalid_names_do_not_run_git(tmp_path, monkeypatch):
    service = WorktreeService(tmp_path, TaskService(TaskStore(tmp_path)))
    def unexpected(*args, **kwargs):
        raise AssertionError("Git should not run")
    monkeypatch.setattr(service, "_git", unexpected)
    for name in ["../escape", "x..y", "-force", "a/b", ""]:
        assert validate_worktree_name(name)
        assert service.create_worktree(name, "task_12345678").startswith("Error:")
