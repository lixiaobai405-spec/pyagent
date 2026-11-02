import asyncio
import json
import subprocess
import sys
import threading
import time

import pytest

from python_agent.core.models import ModelResponse
from python_agent.mechanisms.workflow import (
    Budget, ExecutionLimits, MockAgentRunner, ModelAgentRunner, RunnerOutput,
    SimpleJsonSchema, WorkflowInputError, WorkflowJournal, WorkflowRuntime,
)


def launch(runtime, name="review-changes", **kwargs):
    return asyncio.run(runtime.run_workflow(name, **kwargs))


def test_default_runner_is_unconfigured_and_mock_is_explicit(tmp_path):
    runtime = WorkflowRuntime(tmp_path)
    result = launch(runtime)
    assert result["task"]["status"] == "failed"
    assert "Configure" in result["result"]["error"]
    other = WorkflowRuntime(tmp_path / "other", MockAgentRunner)
    completed = launch(other, args={"changes": "def foo(): pass"})
    assert completed["task"]["status"] == "completed"
    assert "confirmed" in completed["result"]
    assert other.read_last_run() == completed["launched"]["runId"]
    assert runtime.read_last_run() != other.read_last_run()
    assert other.tools()[0].name == "Workflow"
    assert json.loads(other.tools()[0].handler(name="review-changes"))["task"]["status"] == "completed"


def test_journal_recovery_uses_stable_keys_after_partial_failure(tmp_path):
    calls = []
    failed = False

    class Runner:
        def run(self, prompt, schema, label):
            nonlocal failed
            calls.append(prompt)
            if prompt == "second" and not failed:
                failed = True
                raise RuntimeError("interrupted")
            return RunnerOutput(prompt + " result", 2)

    async def script(ctx, args):
        return [await ctx.agent("first"), await ctx.agent("second")]

    runtime = WorkflowRuntime(tmp_path, Runner)
    runtime.register({"name": "recover", "description": "recovery"}, script)
    failed_run = launch(runtime, "recover", args={"x": 1})
    run_id = failed_run["launched"]["runId"]
    assert failed_run["task"]["status"] == "failed"
    assert calls == ["first", "second"]
    # A distinct instance must resume without relying on any process-global cache.
    restored = WorkflowRuntime(tmp_path, Runner)
    restored.register({"name": "recover", "description": "recovery"}, script)
    complete = launch(restored, "recover", resume_from_run_id=run_id)
    assert complete["result"] == ["first result", "second result"]
    assert calls == ["first", "second", "second"]
    assert complete["task"]["usage"] == {"agents": 1, "tokens": 2}
    assert any(p.get("status") == "cached" for p in complete["task"]["progress"])
    with pytest.raises(WorkflowInputError, match="args do not match"):
        launch(restored, "recover", args={"x": 2}, resume_from_run_id=run_id)
    with pytest.raises(WorkflowInputError, match="does not match"):
        launch(restored, resume_from_run_id=run_id)


def test_corrupt_journal_and_snapshot_are_rejected_without_overwrite(tmp_path):
    runtime = WorkflowRuntime(tmp_path, MockAgentRunner)
    result = launch(runtime)
    run_id = result["launched"]["runId"]
    journal = tmp_path / f"{run_id}.journal.jsonl"
    journal.write_text("not json\n", encoding="utf-8")
    with pytest.raises(WorkflowInputError, match="journal record"):
        launch(runtime, resume_from_run_id=run_id)
    assert journal.read_text(encoding="utf-8") == "not json\n"
    snapshot = tmp_path / f"{run_id}.json"
    snapshot.write_text("[]", encoding="utf-8")
    with pytest.raises(WorkflowInputError, match="snapshot"):
        launch(runtime, resume_from_run_id=run_id)


def test_thread_instance_and_process_run_lock(tmp_path):
    runtime = WorkflowRuntime(tmp_path)
    other = WorkflowRuntime(tmp_path)
    run_id = "wf_lock_0123456789abcdef"
    code = "from pathlib import Path; from python_agent.mechanisms.workflow import WorkflowRuntime, WorkflowInputError\ntry:\n with WorkflowRuntime(Path(__import__('sys').argv[1])).workflow_run_lock(__import__('sys').argv[2]): pass\nexcept WorkflowInputError:\n raise SystemExit(23)"
    with runtime.workflow_run_lock(run_id):
        with pytest.raises(WorkflowInputError, match="already active"):
            with runtime.workflow_run_lock(run_id):
                pass
        with pytest.raises(WorkflowInputError, match="already active"):
            with other.workflow_run_lock(run_id):
                pass
        result = subprocess.run([sys.executable, "-c", code, str(tmp_path), run_id], capture_output=True, text=True, timeout=20)
        assert result.returncode == 23, result.stderr
    with other.workflow_run_lock(run_id):
        pass
    assert runtime._run_locks == {}


@pytest.mark.parametrize("args", [[], {"budget": -1}, {"budget": True}, {"budget": float("nan")}, {"budget": "5"}, {"bad": object()}])
def test_invalid_arguments_before_launch(tmp_path, args):
    runtime = WorkflowRuntime(tmp_path, MockAgentRunner)
    with pytest.raises(WorkflowInputError):
        launch(runtime, args=args)
    assert list(tmp_path.iterdir()) == []


def test_registry_is_independent_and_copies_metadata(tmp_path):
    runtime = WorkflowRuntime(tmp_path, MockAgentRunner)
    other = WorkflowRuntime(tmp_path / "other", MockAgentRunner)

    async def script(ctx, args):
        return "done"

    meta = {"name": "custom", "description": "test", "phases": ["one"]}
    runtime.register(meta, script)
    meta["name"] = "changed"
    assert launch(runtime, "custom")["result"] == "done"
    with pytest.raises(WorkflowInputError, match="unknown"):
        launch(other, "custom")
    with pytest.raises(WorkflowInputError):
        runtime.register({"name": "../escape", "description": "bad"}, script)
    with pytest.raises(WorkflowInputError):
        launch(runtime, resume_from_run_id="../bad")


def test_schema_retry_budget_and_caps(tmp_path):
    class Runner:
        def __init__(self):
            self.calls = 0

        def run(self, prompt, schema, label):
            self.calls += 1
            return RunnerOutput({"count": 1} if self.calls > 1 else {"count": "bad"}, 3)

    runner = Runner()
    runtime = WorkflowRuntime(tmp_path, lambda: runner)

    async def script(ctx, args):
        return await ctx.agent("count", schema={"type": "object", "required": ["count"], "properties": {"count": {"type": "integer"}}})

    runtime.register({"name": "retry", "description": "schema retry"}, script)
    result = launch(runtime, "retry", args={"budget": 6})
    assert result["result"] == {"count": 1}
    assert result["task"]["usage"]["tokens"] == 6
    assert runner.calls == 2
    over = launch(runtime, "retry", args={"budget": 2})
    assert over["task"]["status"] == "failed"
    assert "budget" in over["result"]["error"]
    assert SimpleJsonSchema({"type": "integer"}).validate(1.5)[0] is False
    assert SimpleJsonSchema({"type": "number"}).validate(True)[0] is False
    budget = Budget(2)
    budget.add(2)
    assert budget.remaining() == 0
    with pytest.raises(WorkflowInputError):
        budget.add(1)
    limits = ExecutionLimits()
    for _ in range(1000):
        limits.claim_agent()
    with pytest.raises(WorkflowInputError, match="cap"):
        limits.claim_agent()


def test_parallel_concurrency_limit_and_failure_waits_for_journal(tmp_path):
    class Runner:
        def __init__(self):
            self.active = self.maximum = 0
            self.guard = threading.Lock()

        def run(self, prompt, schema, label):
            with self.guard:
                self.active += 1
                self.maximum = max(self.maximum, self.active)
            try:
                time.sleep(0.005)
                if prompt == "fail":
                    raise RuntimeError("one failed")
                return RunnerOutput(prompt, 1)
            finally:
                with self.guard:
                    self.active -= 1

    runner = Runner()
    runtime = WorkflowRuntime(tmp_path, lambda: runner)

    async def script(ctx, args):
        return await ctx.parallel([lambda i=i: ctx.agent("fail" if i == 0 else str(i)) for i in range(24)])

    runtime.register({"name": "parallel", "description": "parallel failure"}, script)
    result = launch(runtime, "parallel")
    assert result["task"]["status"] == "failed"
    assert runner.active == 0
    assert 1 < runner.maximum <= 8
    journal = tmp_path / f"{result['launched']['runId']}.journal.jsonl"
    assert len(journal.read_text(encoding="utf-8").splitlines()) == 23


def test_nested_workflow_shares_budget_and_caps_depth(tmp_path):
    runtime = WorkflowRuntime(tmp_path, MockAgentRunner)

    async def child(ctx, args):
        return await ctx.workflow("child") if args.get("recurse") else await ctx.agent("child")

    async def parent(ctx, args):
        return await ctx.workflow("child", args)

    runtime.register({"name": "child", "description": "child"}, child)
    runtime.register({"name": "parent", "description": "parent"}, parent)
    assert launch(runtime, "parent")["task"]["usage"]["agents"] == 1
    failed = launch(runtime, "parent", args={"recurse": True})
    assert "one level" in failed["result"]["error"]


def test_model_runner_uses_model_response_and_schema():
    class Fake:
        def complete(self, messages, **kwargs):
            assert kwargs["model"] == "test"
            assert "schema" in messages[0]["content"]
            return ModelResponse([{"type": "text", "text": '{"answer": 3}'}], input_tokens=2, output_tokens=3)

    result = ModelAgentRunner(Fake(), "test").run("compute", {"type": "object"})
    assert result == RunnerOutput({"answer": 3}, 5)


def test_cached_schema_is_revalidated(tmp_path):
    runtime = WorkflowRuntime(tmp_path, MockAgentRunner)

    async def script(ctx, args):
        return await ctx.agent("typed", {"type": "integer"})

    runtime.register({"name": "typed", "description": "typed"}, script)
    result = launch(runtime, "typed")
    run_id = result["launched"]["runId"]
    path = tmp_path / f"{run_id}.journal.jsonl"
    entry = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    entry["value"] = "invalid"
    path.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    resumed = launch(runtime, "typed", resume_from_run_id=run_id)
    assert resumed["task"]["status"] == "failed"
    assert "cached agent output" in resumed["result"]["error"]
