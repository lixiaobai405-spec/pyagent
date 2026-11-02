import json
import threading

from python_agent.mechanisms.goals import GoalEvaluation

from conftest import response


def test_plain_response_does_not_call_goal_evaluator(make_session):
    session = make_session([response("你好")])
    result = session.submit("hello")
    assert result.text == "你好" and result.status == "allow"
    assert session.goal.evaluator.calls == []
    assert session.state.total_tokens == 15


def test_tools_pair_results_and_return_to_same_loop(make_session, tmp_path):
    session = make_session([
        response(tools=[("a", "write_file", {"path": "hello.txt", "content": "你好"})]),
        response(tools=[("b", "read_file", {"path": "hello.txt"})]), response("已验证"),
    ])
    assert session.submit("write then read").status == "allow"
    assert (tmp_path / "hello.txt").read_text(encoding="utf-8") == "你好"
    results = [b for m in session.history if isinstance(m["content"], list)
               for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    assert [b["tool_use_id"] for b in results] == ["a", "b"]
    assert "你好" in results[-1]["content"]


def test_permission_denial_becomes_tool_result(make_session, tmp_path):
    session = make_session([response(tools=[("a", "write_file", {"path": "../escape.txt", "content": "bad"})]), response()])
    session.submit("test")
    assert "Permission denied" in session.history[2]["content"][0]["content"]
    assert not (tmp_path.parent / "escape.txt").exists()


def test_goal_continues_until_evidence_is_accepted(make_session):
    session = make_session([response("还没验证"), response("Exit code: 0")],
                           [GoalEvaluation(False, "请提供退出码"), GoalEvaluation(True, "结果已出现")])
    result = session.submit("/goal command exits 0")
    assert result.status == "achieved" and session.goal.active is None
    assert len(session.components.client.calls) == 2
    assert "command exits 0" in session.components.client.calls[-1]["system"]
    assert any(m["content"] == "请提供退出码" for m in session.history)


def test_goal_limit_retains_active_condition(make_session):
    session = make_session([response(), response()], [GoalEvaluation(False, "missing")] * 2, max_turns=2)
    assert session.submit("/goal pass checks").status == "limit"
    assert session.goal.active.condition == "pass checks"
    assert session.submit("/goal").status == "status"
    assert len(session.components.client.calls) == 2


def test_goal_block_limit_retains_condition(make_session):
    session = make_session([response()] * 3, [GoalEvaluation(False, "missing")] * 3, goal_block_cap=1)
    assert session.submit("/goal pass checks").status == "limit"
    assert session.goal.active is not None


def test_goal_evaluator_failure_does_not_claim_success(make_session):
    session = make_session([response()], [RuntimeError("judge unavailable")])
    assert session.submit("/goal pass checks").status == "error"
    assert session.goal.active is not None


def test_impossible_goal_is_reported(make_session):
    session = make_session([response()], [GoalEvaluation(False, "缺少外部条件", True)])
    assert session.submit("/goal external change").status == "failed"
    assert session.goal.last_status["failed"] is True


def test_goal_waits_for_background_and_uses_notification(make_session, monkeypatch):
    session = make_session([response("等待命令"), response("已收到结果")], [GoalEvaluation(True, "exit code present")])
    components = session.components
    from python_agent.core.models import ToolCall
    import time
    completed = threading.Event()
    def process(command, cwd):
        completed.wait(2)
        return "verified", 0
    monkeypatch.setattr(components.shell, "run_process", process)
    components.background.start(ToolCall("a", "bash", {"command": "test"}))
    assert session.submit("/goal test exit code is zero").status == "defer"
    assert session.goal.evaluator.calls == []
    completed.set()
    deadline = time.monotonic() + 2
    while not components.background.has_pending() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert session.poll_events().status == "achieved"
    assert "Exit code: 0" in str(session.goal.evaluator.calls[0][1])
    assert session.poll_events() is None


def test_clear_and_replace_goal_without_extra_model_call(make_session):
    session = make_session([response(), response()], [GoalEvaluation(False, "missing")] * 2, max_turns=1)
    session.submit("/goal old")
    session.submit("/goal new")
    assert session.goal.active.condition == "new"
    assert session.submit("/goal clear").status == "cleared"
    assert session.goal.active is None


def test_model_error_retains_goal(make_session):
    session = make_session([RuntimeError("network failure")])
    assert session.submit("/goal pass checks").status == "error"
    assert session.goal.active is not None


def test_live_workflow_uses_same_client_and_resume_cache(make_session):
    session = make_session([response('[]')])
    workflow = session.components.workflow
    async def step(ctx, args):
        return await ctx.agent(args["prompt"], label="step")
    workflow.register({"name": "test", "description": "offline fake client"}, step)
    tools = session.components.registry.schemas()
    handlers = {"Workflow": workflow.run_workflow_sync}
    assert "Workflow" in {t["name"] for t in tools}
    first = json.loads(handlers["Workflow"](name="test", args={"prompt": "hello"}))
    second = json.loads(handlers["Workflow"](name="test", args={"prompt": "hello"}, resume_from_run_id=first["task"]["runId"]))
    assert first["task"]["status"] == "completed"
    assert first["task"]["usage"]["agents"] == 1
    assert second["task"]["usage"]["agents"] == 0
    assert len(session.components.client.calls) == 1


def test_dynamic_mcp_pool_enters_following_model_turn(make_session):
    session = make_session([
        response(tools=[("a", "connect_mcp", {"name": "docs"})]),
        response(tools=[("b", "mcp__docs__search", {"query": "tools"})]), response(),
    ])
    session.submit("search demo docs")
    assert any(t["name"] == "mcp__docs__search" for t in session.components.client.calls[1]["tools"])
    assert "Found 3 results" in session.history[4]["content"][0]["content"]


def test_async_shell_cannot_prompt_for_approval(make_session):
    session = make_session([])
    output = []
    block = response(tools=[("a", "bash", {"command": "echo test"})]).content[0]
    thread = threading.Thread(target=lambda: output.append(session.components.permissions.check(block)))
    thread.start()
    thread.join(timeout=2)
    assert "asynchronous turn" in output[0]


def test_team_events_are_injected_into_same_conversation(make_session):
    session = make_session([response("收到队友结果")])
    session.components.teams.bus.send("reviewer", "lead", "checks pass", "result")
    assert session.poll_events().text == "收到队友结果"
    assert "checks pass" in str(session.history)


def test_sessions_do_not_share_workspace_or_tasks(make_session):
    first = make_session([])
    second = make_session([])
    first.components.todos.items.append({"content": "only first"})
    assert second.components.todos.items == []
    assert first.components.client is not second.components.client


def test_background_command_is_approved_before_dispatch(make_session, monkeypatch):
    session = make_session([
        response(tools=[("a", "bash", {"command": "echo test", "run_in_background": True})]), response(),
    ])
    called = []
    monkeypatch.setattr(session.components.background, "start", lambda *args: called.append(args))
    session.components.console.reader = lambda prompt: "n"
    session.submit("test")
    assert called == []
    assert "denied by user" in session.history[2]["content"][0]["content"]


def test_background_worker_delivers_completion_once(make_session, monkeypatch):
    session = make_session([])
    components = session.components
    monkeypatch.setattr(components.shell, "run_process", lambda command, cwd: ("verified", 0))
    ready = threading.Event()
    components.hooks.register("PostToolUse", lambda *args: ready.set())
    block = response(tools=[("a", "bash", {"command": "test", "run_in_background": True})]).content[0]
    components.background.start(block)
    assert ready.wait(2)
    import time
    deadline = time.monotonic() + 2
    while not components.background.has_pending() and time.monotonic() < deadline:
        time.sleep(0.01)
    notes = components.background.collect_results()
    assert len(notes) == 1 and "Exit code: 0" in notes[0] and "verified" in notes[0]
    assert components.background.collect_results() == []


def test_memory_extraction_is_connected_to_turn_end(make_session):
    record = [{"name": "Language", "type": "user", "scope": "persistent",
               "description": "Language preference", "body": "Prefer Chinese replies."}]
    session = make_session([response("好的"), response(json.dumps(record))], enable_memory=True)
    assert session.submit("以后请用中文回答").status == "allow"
    assert "Language" in session.components.memory_store.read_memory_index()


