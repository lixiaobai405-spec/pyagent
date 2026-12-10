import json
import os
import subprocess
import sys
from dataclasses import replace

import pytest

from conftest import FakeClient, response
from python_agent.cli import main
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.session import AgentSession
from python_agent.tools.executor import ToolExecutor


@pytest.fixture
def data(tmp_path):
    home = AgentHome(tmp_path / "agent-home")
    return home, ConversationStore(home), ["--agent-home", str(home.root), "--env-file", str(tmp_path / "offline.env")]


def _interactive(base, args, inputs, responses, monkeypatch):
    client = FakeClient(responses)
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    choices = iter(inputs)
    monkeypatch.setattr("builtins.input", lambda _: next(choices))
    assert main([*base, "--no-memory", *args]) == 0
    return client


def test_session_trace_cli_scopes_same_number_by_session_and_registered_workspace(data, tmp_path, monkeypatch, capsys):
    home, conversations, base = data
    (tmp_path / "offline.env").write_text("LLM_MODEL=offline-model\nLLM_API_KEY=local-fake-key\n", encoding="utf-8")
    invocation_count = 0
    execute = ToolExecutor.execute

    def count_execute(self, call, **kwargs):
        nonlocal invocation_count
        invocation_count += 1
        return execute(self, call, **kwargs)

    monkeypatch.setattr(ToolExecutor, "execute", count_execute)
    command = "Write-Output 'step-output'; exit 0" if os.name == "nt" else "printf 'step-output\\n'"
    saved = []
    for project_index in range(2):
        project = tmp_path / f"project-{project_index}"
        project.mkdir()
        for session_index in range(2):
            name = f"fixture-{project_index}-{session_index}"
            filename = f"{name}.txt"
            (project / filename).write_text(name, encoding="utf-8")
            second = ("b", "bash", {"command": command}) if not saved else ("b", "read_file", {"path": filename})
            request = response(tools=[("a", "read_file", {"path": filename}), second])
            request.usage.input_tokens = 80 + project_index * 10 + session_index
            inputs = [f"  {name}  ", "y", "/quit"] if not saved else [name, "/quit"]
            client = _interactive(base, ["--workspace", str(project), "--sessions", "new", name],
                                  inputs, [request, response(f"reply-{name}")], monkeypatch)
            assert len(client.calls) == 2
            entry = home.lookup(project)
            meta = conversations.latest(entry.id)
            run_id = conversations.history(entry.id, meta.id)[0]["turn_id"]
            start, _ = TraceStore(project, storage=WorkspaceStorage(home, project)).read(run_id)
            assert start[0]["source"] == "user" and start[0]["conversation_id"] == meta.id
            saved.append((project, meta.id, run_id, name))
    capsys.readouterr()
    project, conversation_id, run_id, name = saved[0]
    assert invocation_count == 8

    with conversations.writer(home.lookup(project).id, conversation_id) as writer:
        with AgentSession(Settings(project, model="offline-model", enable_memory=False), storage=WorkspaceStorage(home, project),
                          client=FakeClient([]), managed_writer=writer) as session:
            summary = session.submit("/trace turn 1").text
            detail = session.submit("/trace turn 1 02").text
            assert "step-output" in detail and "退出码 0" in detail
            assert f"第 1 轮 | {run_id}" in session.submit("/trace session").text
            assert saved[1][3] in session.submit("/trace 02").text
            assert session.submit(f"/trace {run_id} 02").text == detail
            assert "找不到该轮次" in session.submit(f"/trace turn {saved[1][2]}").text
            assert main([*base, "--sessions", "trace", conversation_id, "01"]) == 0
            assert capsys.readouterr().out.rstrip() == summary
            assert main([*base, "--sessions", "trace", conversation_id, "1", "02"]) == 0
            assert capsys.readouterr().out.rstrip() == detail

    def forbidden(*_args, **_kwargs):
        pytest.fail("offline lookup initialized a client, loaded settings, or ran a tool")

    monkeypatch.setattr(Settings, "load", forbidden)
    monkeypatch.setattr(ToolExecutor, "execute", forbidden)
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=forbidden))
    for index, (_, session_id, own_id, own_name) in enumerate(saved):
        assert main([*base, "--sessions", "trace", session_id, "1"]) == 0
        trace = capsys.readouterr().out
        assert f"{own_name}.txt" in trace and "模型 2 次" in trace
        assert f"输入 {90 + index % 2 + (index // 2) * 10}" in trace
        assert all(other_name not in trace for _, _, _, other_name in saved if other_name != own_name)
        assert main([*base, "--sessions", "trace", session_id]) == 0
        listing = capsys.readouterr().out
        assert f"第 1 轮 | {own_id}" in listing
        assert all(other_id not in listing for _, _, other_id, _ in saved if other_id != own_id)
    for foreign in (saved[1], saved[2]):
        assert main([*base, "--sessions", "trace", conversation_id, foreign[2]]) == 2
        denied = capsys.readouterr()
        assert not denied.out and "在该会话中找不到该轮次" in denied.err and foreign[3] not in denied.err

    assert main([*base, "--sessions", "history", conversation_id]) == 0
    history = capsys.readouterr().out
    assert "第 1 轮" in history and run_id in history and f"  {name}  \n助手\nreply-{name}" in history
    project.rename(tmp_path / "moved-project")
    real_cli = subprocess.run([sys.executable, "-X", "utf8", "-m", "python_agent", "--agent-home", str(home.root),
                               "--env-file", str(tmp_path / "absent.env"), "--workspace", str(project),
                               "--sessions", "trace", conversation_id, run_id, "02"],
                              cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert real_cli.returncode == 0 and real_cli.stdout.rstrip() == detail
    assert main([*base, "--workspace", str(saved[2][0]), "--sessions", "trace", conversation_id]) == 2
    assert "与会话所属工作区不一致" in capsys.readouterr().err
    monkeypatch.setattr(AgentHome, "lookup", forbidden)
    assert main([*base, "--sessions", "trace", conversation_id, "1"]) == 0
    assert capsys.readouterr().out.rstrip() == summary
    assert invocation_count == 8


@pytest.mark.parametrize(("failure", "status"), [("interrupt", "已中断"), ("limit", "达到上限"), ("save", "完成")])
def test_uncommitted_user_turn_is_discoverable_without_consuming_a_number(data, tmp_path, monkeypatch, capsys,
                                                                          failure, status):
    home, conversations, base = data
    entry = home.register(tmp_path)
    meta = conversations.create(entry.id, None, ModelIdentity("anthropic", "offline-service", "offline-model"))
    storage = WorkspaceStorage(home, tmp_path)
    settings = Settings(tmp_path, model="offline-model", enable_memory=False, max_turns=1)
    reply = response("unsaved answer") if failure != "limit" else response(tools=[("a", "list_files", {})])
    client = FakeClient([response("first reply"), reply, response("notification"), response("second reply")])

    def stop(**_kwargs):
        raise KeyboardInterrupt

    def fail_save(_meta):
        raise OSError("injected save failure")

    with conversations.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer, trace_enabled=True) as session:
            assert session.submit("first question").final_text == "first reply"
            first = session.components.trace.latest_id
            with monkeypatch.context() as fault:
                if failure == "interrupt":
                    fault.setattr(client, "create", stop)
                    with pytest.raises(KeyboardInterrupt):
                        session.submit("interrupted question")
                    next(client.responses)
                else:
                    if failure == "save":
                        fault.setattr(writer, "publish_meta", fail_save)
                    session.submit("unsaved question")
            unsaved = session.components.trace.latest_id
            session.components.teams.bus.send("reviewer", "lead", "sample event", "result")
            assert session.poll_events().final_text == "notification"
            notification = session.components.trace.latest_id
            assert session.submit("second question").final_text == "second reply"
            second = session.components.trace.latest_id
            listing = session.submit("/trace session").text
            assert listing.index(second) < listing.index(unsaved) < listing.index(first)
            assert listing.count(first) == listing.count(second) == 1 and notification not in listing
            assert f"未保存到聊天 | {unsaved}" in listing and f"第 2 轮 | {second}" in listing
            assert status in session.submit(f"/trace turn {unsaved}").text.splitlines()[0]
            assert second in session.submit("/trace turn 2").text
            assert "找不到该轮次" in session.submit(f"/trace turn {notification}").text

    trace_store = TraceStore(tmp_path, storage=storage)
    notification_events, _ = trace_store.read(notification)
    assert notification_events[0]["source"] == "notification" and "conversation_id" not in notification_events[0]
    assert [row["turn_id"] for row in conversations.history(entry.id, meta.id)] == [first, second]
    capsys.readouterr()
    assert main([*base, "--sessions", "trace", meta.id, unsaved]) == 0
    assert status in capsys.readouterr().out.splitlines()[0]


def test_legacy_missing_and_unended_traces_remain_read_only(data, tmp_path, capsys):
    home, conversations, base = data
    entry = home.register(tmp_path)
    meta = conversations.create(entry.id, None, ModelIdentity("anthropic", "offline-service", "offline-model"))
    legacy, missing, unreadable, unended, unknown, unrelated, conflicting = (character * 32 for character in "1acdefb")
    with conversations.writer(entry.id, meta.id) as writer:
        for run_id in (legacy, missing, unreadable, conflicting):
            writer.save_turn(turn_id=run_id, question="original question", answer="original answer", messages=[])
    data_dir = home.directory(entry)
    (data_dir / "sessions" / meta.id / "commit.lock").unlink()
    traces = home.data_directory(entry, "traces")
    traces.mkdir(parents=True)
    usage = home.data_directory(entry, "usage")
    usage.mkdir()
    (usage / "requests.jsonl").write_text("", encoding="utf-8")
    (traces / f"{unreadable}.jsonl").mkdir()

    def journal(run_id, events):
        lines = (json.dumps({"schema_version": 1, "run_id": run_id, "time": "2000-01-01T00:00:00+00:00", **event})
                 for event in events)
        (traces / f"{run_id}.jsonl").write_text("{broken line\n" + "\n".join(lines) + "\n", encoding="utf-8")

    step = {"event": "tool_start", "step": 1, "tool": "read_file", "target": "legacy-step"}
    journal(legacy, [{"event": "run_start", "source": "user"}, step,
                     {"event": "tool_end", "step": 1, "status": "ok", "elapsed": 10 ** 400},
                     {"event": "run_end", "status": "ok", "elapsed": 1},
                     {"event": "run_end", "status": "error", "elapsed": float("inf")}])
    journal(unended, [{"event": "run_start", "source": "user", "conversation_id": meta.id},
                      {**step, "target": "unfinished-step"}])
    journal(unknown, [{"event": "run_start", "source": "user"}, {**step, "target": "unknown-step"}])
    journal(unrelated, [{"event": "run_start", "source": "notification", "conversation_id": meta.id},
                       {**step, "target": "unrelated-step"}])
    another = conversations.create(entry.id, None, meta.identity)
    journal(conflicting, [{"event": "run_start", "source": "user", "conversation_id": another.id},
                          {**step, "target": "conflicting-step"}])
    before = {path.relative_to(data_dir): path.read_bytes() for path in data_dir.rglob("*") if path.is_file()}
    assert main([*base, "--sessions", "trace", meta.id]) == 0
    listing = capsys.readouterr().out
    assert f"第 1 轮 | {legacy}" in listing and f"第 2 轮 | {missing}" in listing
    assert f"第 4 轮 | {conflicting}" in listing and "conflicting-step" not in listing
    assert "未保存到聊天" in listing and "未结束" in listing and listing.count("无可用追踪") == 3
    assert listing.index(missing) < listing.index(legacy) and unknown not in listing and unrelated not in listing
    for selector in ("1", legacy):
        assert main([*base, "--sessions", "trace", meta.id, selector]) == 0
        output = capsys.readouterr().out
        assert legacy in output and "legacy-step" in output and "已跳过 3 条" in output
    for selector in (missing, unreadable):
        assert main([*base, "--sessions", "trace", meta.id, selector]) == 0
        assert "无可用追踪" in capsys.readouterr().out
    for selector in (unknown, unrelated, conflicting, "4", "5"):
        assert main([*base, "--sessions", "trace", meta.id, selector]) == 2
        result = capsys.readouterr()
        assert not result.out and "在该会话中找不到该轮次" in result.err
    assert main([*base, "--sessions", "trace", meta.id, unended.upper(), "01"]) == 0
    assert "unfinished-step" in capsys.readouterr().out
    after = {path.relative_to(data_dir): path.read_bytes() for path in data_dir.rglob("*") if path.is_file()}
    assert after == before


def test_trace_off_preserves_chat_and_transient_trace_commands_stay_available(data, tmp_path, capsys):
    home, conversations, base = data
    entry = home.register(tmp_path)
    meta = conversations.create(entry.id, None, ModelIdentity("anthropic", "offline-service", "offline-model"))
    storage = WorkspaceStorage(home, tmp_path)
    settings = Settings(tmp_path, model="offline-model", enable_memory=False)
    with conversations.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=FakeClient([response("saved reply")]), storage=storage,
                          managed_writer=writer, trace_enabled=False) as session:
            assert session.submit("saved question").final_text == "saved reply"
            assert "无可用追踪" in session.submit("/trace turn 1").text
    assert main([*base, "--sessions", "history", meta.id]) == 0
    assert "saved question\n助手\nsaved reply" in capsys.readouterr().out
    assert not storage.read_dir("traces").exists()
    with AgentSession(settings, client=FakeClient([response("transient reply")]), storage=storage,
                      trace_enabled=True) as session:
        assert "临时会话" in session.submit("/trace session").text
        assert session.submit("transient question").final_text == "transient reply"
        run_id = session.components.trace.latest_id
        assert "临时会话" in session.submit("/trace turn 1 02").text
        assert run_id in session.submit("/trace list").text
        events, _ = TraceStore(tmp_path, storage=storage).read(run_id)
        assert "conversation_id" not in events[0]
