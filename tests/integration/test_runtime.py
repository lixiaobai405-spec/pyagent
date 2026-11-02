import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from python_agent.mechanisms.workflow import WorkflowRuntime, WorkflowInputError, MockAgentRunner
from python_agent.mechanisms.workflow.registry import validate_meta
from python_agent.mechanisms.workflow.samples import DEMO_CHANGES
from python_agent.mechanisms.scheduler import validate_cron
from python_agent.config import ConfigError, Settings


@pytest.fixture
def workflow(tmp_path):
    return WorkflowRuntime(tmp_path / ".runtime", runner_factory=MockAgentRunner)


def test_config_has_no_global_environment_side_effects(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("MODEL_ID=file-model\nANTHROPIC_API_KEY=fake-only\n", encoding="utf-8")
    monkeypatch.setenv("MODEL_ID", "process-model")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = Settings.load(tmp_path, env)
    assert settings.model == "process-model" and settings.api_key == "fake-only"
    assert "ANTHROPIC_API_KEY" not in os.environ
    assert "fake-only" not in repr(settings)


def test_missing_config_has_actionable_error(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_ID"):
        Settings(tmp_path).validate()


@pytest.mark.parametrize("credential", ["api_key", "auth_token", "both"])
def test_real_sdk_constructor_uses_exactly_one_explicit_credential(tmp_path, credential, monkeypatch):
    # No messages.create call: exercise SDK initialization without network access.
    from python_agent.bootstrap import create_components
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unrelated-env-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "unrelated-env-token")
    settings = Settings(tmp_path, model="offline-model",
                        api_key="offline-key" if credential in {"api_key", "both"} else "",
                        auth_token="offline-token" if credential in {"auth_token", "both"} else "")
    components = create_components(settings)
    try:
        if credential == "auth_token":
            assert components.client.auth_token == "offline-token"
            assert not components.client.api_key
        else:
            assert components.client.api_key == "offline-key"
            assert not components.client.auth_token
    finally:
        components.client.close()


@pytest.mark.parametrize("kwargs", [{"max_turns": 0}, {"goal_block_cap": -1}, {"api_timeout": 0}])
def test_config_rejects_invalid_limits(tmp_path, kwargs):
    with pytest.raises(ConfigError):
        Settings(tmp_path, **kwargs).validate(require_credentials=False)


def test_task_dependencies_claim_and_completion(make_session):
    components = make_session([]).components
    first = components.tasks.create_task("first")
    second = components.tasks.create_task("second")
    components.tasks.update_task(second.id, [first.id])
    assert not components.tasks.can_start(second.id)
    assert not components.tasks.claim_task(second.id).startswith("Claimed ")
    assert components.tasks.claim_task(first.id).startswith("Claimed ")
    assert components.tasks.complete_task(first.id).startswith("Completed ")
    assert components.tasks.can_start(second.id)


def test_task_graph_rejects_cycle(make_session):
    components = make_session([]).components
    first, second = components.tasks.create_task("first"), components.tasks.create_task("second")
    components.tasks.update_task(second.id, [first.id])
    with pytest.raises(ValueError, match="cycl"):
        components.tasks.update_task(first.id, [second.id])


@pytest.mark.parametrize("path", ["../escape", "../../outside", "nested/../../../outside"])
def test_file_tools_cannot_escape_workspace(make_session, path):
    components = make_session([]).components
    with pytest.raises(ValueError):
        components.workspace.resolve(path)


def test_shell_runs_powershell_and_reports_exit_code(make_session):
    if os.name != "nt":
        pytest.skip("Windows-specific shell contract")
    components = make_session([]).components
    assert "Exit code: 0\n" in components.shell.run("$x = '你好'; Write-Output $x")
    assert "你好" in components.shell.run("Write-Output '你好'")
    assert "status 7" in components.shell.run("exit 7")


def test_nested_task_lock_is_reentrant(make_session):
    components = make_session([]).components
    with components.tasks.store.lock():
        with components.tasks.store.lock():
            components.tasks.create_task("nested")
    assert len(components.tasks.list_tasks()) == 1


def test_workflow_demo_resumes_without_new_calls(workflow):
    args = {"budget": None, "changes": DEMO_CHANGES}
    first = asyncio.run(workflow.run_workflow("review-changes", args))
    second = asyncio.run(workflow.run_workflow("review-changes", args, first["task"]["runId"]))
    assert first["task"]["status"] == "completed"
    assert second["task"]["usage"] == {"agents": 0, "tokens": 0}


def test_workflow_cross_process_lock_rejects_concurrent_resume(workflow):
    ident = "wf_lock-test_0123456789abcdef"
    code = '''from python_agent.mechanisms.workflow import WorkflowRuntime, WorkflowInputError
from pathlib import Path
import sys
w = WorkflowRuntime(Path(sys.argv[1]))
try:
    with w.workflow_run_lock(sys.argv[2]):
        print("unexpected acquired")
except WorkflowInputError:
    print("locked")
'''
    with workflow.workflow_run_lock(ident):
        result = subprocess.run([sys.executable, "-c", code, str(workflow.store), ident],
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "locked"
    with workflow.workflow_run_lock(ident):
        pass


@pytest.mark.parametrize("name", ["../escape", "nested/name", "", "bad name"])
def test_workflow_names_cannot_escape_store(workflow, name):
    with pytest.raises(WorkflowInputError):
        validate_meta({"name": name, "description": "test"})


def test_workflow_rejects_changed_resume_args(workflow):
    args = {"changes": DEMO_CHANGES}
    first = asyncio.run(workflow.run_workflow("review-changes", args))
    with pytest.raises(WorkflowInputError, match="args"):
        asyncio.run(workflow.run_workflow("review-changes", {"changes": "changed"}, first["task"]["runId"]))


def test_memory_store_roundtrip_and_path_boundary(make_session):
    memory = make_session([]).components.memory_store
    memory.write_memory_file("Preference", "user", "Language", "Use Chinese")
    assert "Preference" in memory.read_memory_index()
    assert "Use Chinese" in memory.read_memory_file("preference.md")
    with pytest.raises(ValueError):
        memory.memory_path("../secret")


def test_cron_validation_and_one_shot_delivery(make_session):
    components = make_session([]).components
    assert validate_cron("* * * * *") is None
    assert validate_cron("99 * * * *") is not None
    job = components.scheduler.schedule_job("* * * * *", "test", recurring=False, durable=True)
    components.scheduler.tick()
    assert components.scheduler.consume_queue()[0].id == job.id
    components.scheduler.acknowledge([job])
    assert job.id not in components.scheduler.jobs


def test_builtin_and_workspace_skills_are_loaded(make_session, tmp_path):
    manifest = tmp_path / "skills" / "local" / "SKILL.md"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("---\nname: local\ndescription: local skill\n---\nDo local work.", encoding="utf-8")
    components = make_session([]).components
    assert "code-review" in components.skills.records
    assert "agent-builder" in components.skills.records
    assert "local skill" in components.skills.catalog()
    assert "Do local work." in components.skills.load("local")


def test_teammate_shutdown_stops_idle_worker_and_releases_assignment(make_session):
    import time
    from conftest import response
    session = make_session([response("finished")])
    components = session.components
    task = components.tasks.create_task("assigned")
    components.teams.spawn_teammate("worker", "tester", "do task", task_id=task.id)
    deadline = time.monotonic() + 3
    while components.teams.active.get("worker") == "working" and time.monotonic() < deadline:
        time.sleep(0.01)
    session.close()
    assert not components.teams.threads["worker"].is_alive()
    assert "worker" not in components.teams.active
    assert components.tasks.load_task(task.id).status == "pending"


