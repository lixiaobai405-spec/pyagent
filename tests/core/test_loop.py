"""通过公开会话验证循环顺序，不依赖旧模块全局状态。"""

from datetime import datetime
import json
from types import SimpleNamespace
import pytest

from python_agent.config import Settings
from python_agent.session import AgentSession
from python_agent.core.models import ModelResponse
from python_agent.mechanisms.scheduler import Scheduler
from examples._support import FakeModel, tool_response


def settings(root):
    return Settings(root, model="fake", enable_memory=False)


def test_solo_prompt_leaves_dependency_instructions_on_task_tool(tmp_path):
    model = FakeModel(["done"])
    with AgentSession(settings(tmp_path), model=model) as session:
        session.submit("make a solo change")
    request = model.calls[0]
    assert "For solo changes" in request["system"]
    assert "Create task nodes first" not in request["system"]
    update = next(tool for tool in request["tools"] if tool["name"] == "update_task")
    assert "IDs returned by create_task" in update["description"]


def test_prompt_uses_start_time_of_each_user_and_event_turn(tmp_path, monkeypatch):
    (tmp_path / "data.txt").write_text("data", encoding="utf-8")
    times = iter(datetime(2026, 12, 8, 10, 0, second) for second in range(3))
    clock = SimpleNamespace(now=lambda: next(times))
    monkeypatch.setattr("python_agent.core.loop.datetime", clock)

    def read(call_id):
        return tool_response("read_file", {"path": "data.txt"}, call_id)

    model = FakeModel([read("first"), read("second"), "done", read("scheduled"), "event done", "next done"])

    with AgentSession(settings(tmp_path), model=model) as session:
        assert session.submit("read twice").status == "allow"
        scheduler = session.components.scheduler
        scheduler.schedule_job("* * * * *", "scheduled read", recurring=False)
        scheduler.tick(datetime(2026, 12, 8, 10, 1))
        assert session.poll_events().status == "allow"
        assert session.submit("next request").status == "allow"

    prompts = [call["system"] for call in model.calls]
    assert prompts[0] == prompts[1] == prompts[2]
    assert prompts[3] == prompts[4]
    assert "Turn start time: 2026-12-08T10:00:00" in prompts[0]
    assert "Turn start time: 2026-12-08T10:00:01" in prompts[3]
    assert "Turn start time: 2026-12-08T10:00:02" in prompts[5]


def test_persisted_claim_conflict_reaches_model_and_trace(tmp_path):
    with AgentSession(settings(tmp_path), model=FakeModel([])) as original:
        tasks = original.components.tasks
        held = tasks.create_task("active").id
        other = tasks.create_task("next").id
        assert tasks.claim_task(held).startswith("Claimed ")
    model = FakeModel([tool_response("claim_task", {"task_id": other}, "conflict"),
                       tool_response("write_file", {"path": "ok.txt", "content": "ok"}, "write"), "done"])
    with AgentSession(settings(tmp_path), model=model, trace_enabled=True) as resumed:
        assert resumed.submit("continue").status == "allow"
        tasks = resumed.components.tasks
        assert tasks.load_task(held).status == "in_progress" and tasks.load_task(other).status == "pending"
        trace = resumed.components.trace
        events, _ = trace.store.read(trace.latest_id)
    assert [e["status"] for e in events if e["event"] == "tool_end"] == ["failed", "ok"]
    conflict = json.loads(model.calls[1]["messages"][-1]["content"][0]["content"])
    assert (conflict["status"], conflict["task_id"], conflict["current_task_id"]) == ("error", other, held)
    assert (tmp_path / "ok.txt").read_text() == "ok"


def test_non_truncated_tool_turn_resets_output_budget(tmp_path):
    (tmp_path / "data.txt").write_text("data", encoding="utf-8")
    model = FakeModel([ModelResponse([{"type": "text", "text": "partial"}], "max_tokens"),
                       tool_response("read_file", {"path": "data.txt"}), "done"])
    with AgentSession(settings(tmp_path), model=model) as session:
        assert session.submit("read").status == "allow"
    assert [call["max_tokens"] for call in model.calls] == [8000, 16000, 8000]


def test_batched_reads_do_not_inject_user_todo_reminder(tmp_path):
    (tmp_path / "data.txt").write_text("data", encoding="utf-8")
    calls = [tool_response("read_file", {"path": "data.txt"}, str(i)).content[0] for i in range(3)]
    todos = [{"content": "verify", "status": "completed"}]
    model = FakeModel([ModelResponse(calls, "tool_use"), tool_response("todo_write", {"todos": todos}), "done"])
    with AgentSession(settings(tmp_path), model=model) as session:
        assert session.submit("inspect").status == "allow"
        assert session.components.todos.items == todos
    messages = model.calls[1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert [b["tool_use_id"] for b in messages[-1]["content"]] == ["0", "1", "2"]


def test_completion_keeps_user_approval_and_leaves_scheduled_work_queued(tmp_path, monkeypatch):
    original = "x" * 205000
    (tmp_path / "large.txt").write_text(original, encoding="utf-8")
    model = FakeModel([
        tool_response("read_file", {"path": "large.txt"}, "large"),
        tool_response("bash", {"command": "echo next"}, "next"),
        "done", "scheduled done",
    ])
    with AgentSession(settings(tmp_path), model=model) as session:
        old = [{"role": "user", "content": f"old message {i}"} for i in range(54)]
        session.history.extend(old)
        scheduler = session.components.scheduler
        scheduler.schedule_job("* * * * *", "scheduled work", recurring=False)
        notes = iter([[], ["<task_notification>finished</task_notification>"]])
        monkeypatch.setattr(session.components.background, "collect_results", lambda: next(notes, []))
        shell_calls = []
        monkeypatch.setattr(session.components.shell, "run",
                            lambda command, cwd: shell_calls.append(command) or "ran")
        session.components.console.reader = lambda _: pytest.fail("no-prompt must not ask for approval")
        session.components.permissions.set_mode("no-prompt")
        session.components.hooks.register("PostToolUse", lambda *_: scheduler.tick(datetime(2026, 11, 2, 12, 0)))
        assert session.submit("inspect").status == "allow"
        assert shell_calls == ["echo next"]
        assert scheduler.has_pending()
        assert session.poll_events().text == "scheduled done"
        assert not scheduler.has_pending()
        messages = model.calls[1]["messages"]
        assert messages[-1]["content"][0]["text"] == "<task_notification>finished</task_notification>"
        block, = messages[-2]["content"]
        assert block["tool_use_id"] == "large"
        assert block["content"] == original
        assert messages[:len(old)] == old and len(model.calls) == 4
        assert "[Scheduled]" not in str(model.calls[2]["messages"])
        assert model.calls[3]["messages"][-1]["content"] == "[Scheduled] scheduled work"
        assert "compact" not in {tool["name"] for tool in model.calls[1]["tools"]}


def test_final_answer_survives_history_compaction(tmp_path):
    model = FakeModel(["summary", "visible final answer"])
    with AgentSession(settings(tmp_path), model=model) as session:
        session.components.context.limit = 50
        session.history.extend({"role": "user", "content": "old history " * 40} for _ in range(10))
        result = session.submit("current request")
        assert result.text == "visible final answer"
        assert len(session.history) == 2
        assert list((tmp_path / ".transcripts").glob("*.jsonl"))


def test_stop_before_processing_response_preserves_durable_cron(tmp_path):
    class StopAfterReply(FakeModel):
        def complete(self, *args, **kwargs):
            result = super().complete(*args, **kwargs)
            session.components.stop_event.set()
            return result
    model = StopAfterReply([tool_response("write_file", {"path": "should-not-exist.txt", "content": "bad"})])
    with AgentSession(settings(tmp_path), model=model) as session:
        scheduler = session.components.scheduler
        job = scheduler.schedule_job("* * * * *", "important scheduled task", recurring=False, durable=True)
        scheduler.tick(datetime(2026, 11, 2, 12, 0))
        assert session.poll_events().status == "stopped"
        assert "[Scheduled] important scheduled task" in str(model.calls[0]["messages"])
        reloaded = Scheduler(tmp_path)
        assert job.id in reloaded.jobs and reloaded.has_pending()
        assert not (tmp_path / "should-not-exist.txt").exists()


def test_stale_model_compact_call_preserves_full_context(tmp_path, monkeypatch):
    model = FakeModel([tool_response("compact", {}), "done"])
    with AgentSession(settings(tmp_path), model=model) as session:
        calls = []
        def compact(messages, active_request):
            calls.append(active_request)
            return messages
        monkeypatch.setattr(session.components.context, "compact", compact)
        session.components.scheduler.schedule_job("* * * * *", "important scheduled task", recurring=False)
        session.components.scheduler.tick(datetime(2026, 11, 2, 12, 0))
        assert session.submit("original user request").status == "allow"
        assert calls == []
        assert model.calls[1]["messages"][0]["content"] == "original user request"
        assert session.state.active_request == "original user request"
        assert session.components.scheduler.has_pending()


def test_truncation_limit_releases_completed_task_lease(tmp_path):
    partial = ModelResponse([{"type": "text", "text": "partial"}], "max_tokens")
    with AgentSession(settings(tmp_path), model=FakeModel([partial] * 4)) as session:
        tasks = session.components.tasks
        task = tasks.create_task("done")
        tasks.claim_task(task.id)
        tasks.complete_task(task.id)
        assert "agent" in tasks.assignments
        assert session.submit("summarize").status == "limit"
        assert "agent" not in tasks.assignments
        assert tasks.load_task(task.id).status == "completed"


@pytest.mark.parametrize("max_turns", [1, 40])
def test_stop_between_tools_cancels_remaining_calls_and_keeps_results_paired(tmp_path, max_turns):
    calls = tool_response("write_file", {"path": "first.txt", "content": "first"}, "first").content
    calls += tool_response("write_file", {"path": "after-stop.txt", "content": "bad"}, "second").content
    from dataclasses import replace
    with AgentSession(replace(settings(tmp_path), max_turns=max_turns), model=FakeModel([ModelResponse(calls, "tool_use")])) as session:
        session.components.hooks.register("PostToolUse", lambda *args: session.components.stop_event.set())
        assert session.submit("two writes").status == "stopped"
        assert (tmp_path / "first.txt").exists()
        assert not (tmp_path / "after-stop.txt").exists()
        results = session.history[-1]["content"]
        assert [block["tool_use_id"] for block in results] == ["first", "second"]
        assert "cancelled" in results[-1]["content"].lower()


def test_scheduled_authority_survives_deferred_turn_and_compact_command(tmp_path):
    model = FakeModel(["waiting", "scheduled waiting", "factual summary"])
    with AgentSession(settings(tmp_path), model=model) as session:
        session.components.teams.plan_gates["pending-worker"] = "pending"
        scheduler = session.components.scheduler
        scheduler.schedule_job("* * * * *", "complete scheduled request after background", recurring=False)
        scheduler.tick(datetime(2026, 11, 2, 12, 0))
        assert session.submit("/goal original user goal").status == "defer"
        assert session.poll_events().status == "defer"
        session.submit("/compact")
        assert "Run scheduled task: complete scheduled request after background" in session.history[0]["content"]
        assert "original user goal" in session.state.active_request


def test_stop_hook_prevents_goal_and_memory_auxiliary_calls(tmp_path):
    from dataclasses import replace
    model = FakeModel(["final response"])
    with AgentSession(replace(settings(tmp_path), enable_memory=True), model=model) as session:
        session.components.hooks.register("Stop", lambda *args: session.components.stop_event.set())
        assert session.submit("/goal verified evidence required").status == "stopped"
        assert len(model.calls) == 1
