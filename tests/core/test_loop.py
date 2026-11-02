"""通过公开会话验证循环顺序，不依赖旧模块全局状态。"""

from datetime import datetime
import pytest

from python_agent.config import Settings
from python_agent.session import AgentSession
from python_agent.core.models import ModelResponse
from python_agent.mechanisms.scheduler import Scheduler
from examples._support import FakeModel, tool_response


def settings(root):
    return Settings(root, model="fake", enable_memory=False)


def test_non_truncated_tool_turn_resets_output_budget(tmp_path):
    (tmp_path / "data.txt").write_text("data", encoding="utf-8")
    model = FakeModel([ModelResponse([{"type": "text", "text": "partial"}], "max_tokens"),
                       tool_response("read_file", {"path": "data.txt"}), "done"])
    with AgentSession(settings(tmp_path), model=model) as session:
        assert session.submit("read").status == "allow"
    assert [call["max_tokens"] for call in model.calls] == [8000, 16000, 8000]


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
        assert session.submit("do work").status == "stopped"
        reloaded = Scheduler(tmp_path)
        assert job.id in reloaded.jobs and reloaded.has_pending()
        assert not (tmp_path / "should-not-exist.txt").exists()


def test_manual_compaction_preserves_scheduled_authoritative_request(tmp_path, monkeypatch):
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
        assert "original user request" in calls[0] and "important scheduled task" in calls[0]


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
    model = FakeModel(["waiting", "factual summary"])
    with AgentSession(settings(tmp_path), model=model) as session:
        session.components.teams.plan_gates["pending-worker"] = "pending"
        scheduler = session.components.scheduler
        scheduler.schedule_job("* * * * *", "complete scheduled request after background", recurring=False)
        scheduler.tick(datetime(2026, 11, 2, 12, 0))
        assert session.submit("/goal original user goal").status == "defer"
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
