"""任务状态、依赖与磁盘兼容性；不需要模型或真实工作区。"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from python_agent.mechanisms.tasks import TaskService, TaskStore


def test_dependencies_cycle_and_ownership(tmp_path):
    service = TaskService(TaskStore(tmp_path))
    first = service.create_task("first")
    second = service.create_task("second")
    service.update_task(second.id, [first.id, first.id])
    assert service.load_task(second.id).blockedBy == [first.id]
    with pytest.raises(ValueError, match="cycle"):
        service.update_task(first.id, [second.id])
    assert service.claim_task(second.id).startswith("Blocked by:")
    assert service.claim_task(first.id, "alice").startswith("Claimed ")
    assert "cannot complete" in service.complete_task(first.id, "bob")
    assert "Completed" in service.complete_task(first.id, "alice")
    assert service.can_start(second.id)
    assert "must finish" in service.claim_task(second.id, "alice")
    assert service.release_completed_assignment("alice")
    assert service.claim_task(second.id, "alice").startswith("Claimed ")
    service.release_owner("alice")
    assert service.load_task(second.id).status == "pending"
    assert service.load_task(second.id).owner is None


def test_legacy_format_and_guard(tmp_path):
    directory = tmp_path / ".tasks"
    directory.mkdir()
    legacy = {"id": "task_0123abcd", "subject": "old", "description": "", "status": "pending", "owner": None, "blockedBy": []}
    (directory / "task_0123abcd.json").write_text(json.dumps(legacy), encoding="utf-8")
    service = TaskService(TaskStore(tmp_path))
    assert service.load_task(legacy["id"]).worktree is None
    assert service.claim_task(legacy["id"]).startswith("Claimed ")
    service.completion_guard = lambda owner: "plan status is pending"
    assert "plan status is pending" in service.complete_task(legacy["id"])
    with service.store.lock():
        with service.store.lock():
            service.store.save(service.load_task(legacy["id"]))
    assert set(json.loads((directory / "task_0123abcd.json").read_text())) == {*legacy, "worktree"}
    for task_id in ["../task_0123abcd", "task_BAD", "task_0123abcd/../x"]:
        with pytest.raises(ValueError):
            service.load_task(task_id)


def test_atomic_claim_across_service_instances(tmp_path):
    task = TaskService(TaskStore(tmp_path)).create_task("one")
    def claim(owner):
        return TaskService(TaskStore(tmp_path)).claim_task(task.id, owner)
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(claim, ["a", "b", "c", "d"]))
    assert sum(result.startswith("Claimed ") for result in results) == 1


def test_services_keep_independent_state(tmp_path):
    a = TaskService(TaskStore(tmp_path / "a"))
    b = TaskService(TaskStore(tmp_path / "b"))
    a.claim_task(a.create_task("only a").id)
    assert b.list_tasks() == []
    assert b.assignments == {}


def test_claim_is_atomic_across_processes(tmp_path):
    task = TaskService(TaskStore(tmp_path)).create_task("cross process")
    code = (
        "from pathlib import Path; import sys; "
        "from python_agent.mechanisms.tasks import TaskService,TaskStore; "
        "print(TaskService(TaskStore(Path(sys.argv[1]))).claim_task(sys.argv[2],sys.argv[3]))"
    )
    processes = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), task.id, owner], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for owner in ["a", "b", "c"]]
    outputs = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0, stderr
        outputs.append(stdout.strip())
    assert sum(output.startswith("Claimed ") for output in outputs) == 1
