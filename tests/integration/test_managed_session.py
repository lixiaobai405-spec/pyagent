import re
from types import SimpleNamespace as NS

import pytest

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.core.models import ToolCall
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.session import AgentSession


@pytest.fixture
def managed(tmp_path):
    home = AgentHome(tmp_path / "data")
    project = tmp_path / "project"
    project.mkdir()
    entry = home.register(project)
    storage = WorkspaceStorage(home, project)
    store = ConversationStore(home)
    meta = store.create(entry.id, None, ModelIdentity("anthropic", "service", "offline"))
    return store, entry, meta, storage


def test_resume_preserves_protocol_blocks_and_references_without_replaying_tools(managed, monkeypatch):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False)
    large_text = "示例项目数据\r\n" * 9000
    source = storage.workspace / "sample.txt"
    with source.open("w", encoding="utf-8", newline="") as handle:
        handle.write(large_text)
    tools = response(tools=[("read", "read_file", {"path": "sample.txt"})])
    tools.content.insert(0, NS(type="text", text="先查看文件。"))
    tools.content.insert(0, {"type": "thinking", "thinking": "保留协议块", "signature": "sample-signature"})
    with store.writer(entry.id, meta.id) as writer:
        first = FakeClient([tools, response("  已查看。  ")])
        with AgentSession(settings, client=first, storage=storage, managed_writer=writer) as session:
            result = session.submit("  请看文件。  ")
            assert result.text == "先查看文件。\n\n  已查看。  "
            assert result.final_text == "  已查看。  "
            assert store.history(entry.id, meta.id)[0]["turn_id"] == session.components.usage.recorder.last_turn_id

    source.rename(source.with_suffix(".moved"))
    with store.writer(entry.id, meta.id) as writer:
        second = FakeClient([response("可以续接。")])
        with AgentSession(settings, client=second, storage=storage, managed_writer=writer) as session:
            def no_tool_execution(*_args):
                pytest.fail("the historical tool must not execute again")

            monkeypatch.setattr(session.components.executor, "execute", no_tool_execution)
            assert session.submit("接着说").text == "可以续接。"
            messages = second.calls[0]["messages"]
            call = messages[1]["content"]
            assert call[0]["signature"] == "sample-signature"
            assert call[-1]["id"] == messages[2]["content"][0]["tool_use_id"] == "read"
            assert messages[2]["content"][0]["content"] == large_text
            assert session.goal.active is None and not session.has_running_work()

    rows = store.history(entry.id, meta.id)
    assert [(row["question"], row["answer"]) for row in rows] == [
        ("  请看文件。  ", "  已查看。  "), ("接着说", "可以续接。"),
    ]


def test_compaction_keeps_visible_history_independent_of_context(managed):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False)
    client = FakeClient([response("第一轮早期原文"), response("概括"), response("第二轮答复")])
    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            session.submit("  第一问  ")
            assert session.submit("/compact").status == "status"
            assert len(store.history(entry.id, meta.id)) == 1
            session.submit("第二问")
        context = writer.resume().messages
        assert "第一轮早期原文" not in str(context)
        assert re.search(r"transcript:[a-f0-9]{32}", context[0]["content"])
    assert [row["answer"] for row in store.history(entry.id, meta.id)] == ["第一轮早期原文", "第二轮答复"]
    assert store.history(entry.id, meta.id)[0]["question"] == "  第一问  "


def test_completed_refusal_is_saved_but_incomplete_responses_filter_is_still_displayed(managed):
    store, entry, _, storage = managed
    identity = ModelIdentity("openai_responses", "service", "offline")
    meta = store.create(entry.id, None, identity)
    settings = Settings(storage.workspace, protocol=identity.protocol, model=identity.model, enable_memory=False)
    client = NS(responses=FakeClient([
        NS(status="completed", output=[{"type": "message",
                                       "content": [{"type": "refusal", "refusal": "已明确拒绝"}]}]),
        NS(status="incomplete", output=[], incomplete_details=NS(reason="content_filter")),
    ]))
    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            assert session.submit("第一问").final_text == "已明确拒绝"
            saved = writer.resume()
            filtered = session.submit("第二问")
            assert filtered.status == "allow" and "过滤" in filtered.text
            assert filtered.final_text is None
        assert writer.resume() == saved
    assert [row["answer"] for row in store.history(entry.id, meta.id)] == ["已明确拒绝"]


@pytest.mark.parametrize("case", ["error", "limit", "interrupt", "empty", "pause", "storage"])
def test_unsaved_turn_reopens_at_the_prior_complete_reply(managed, monkeypatch, capsys, case):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False, max_turns=1)
    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=FakeClient([response("完成")]), storage=storage, managed_writer=writer) as session:
            session.submit("前一轮")
        saved = writer.resume()
        client = FakeClient({
            "error": [ValueError("mock error")],
            "limit": [response(tools=[("inspect", "list_files", {})])],
            "interrupt": [],
            "empty": [response("  ")],
            "pause": [NS(content=[NS(type="text", text="in progress")], stop_reason="pause_turn")],
            "storage": [response("实时回复仍可读")],
        }[case])
        if case == "interrupt":
            def stop(**_kwargs):
                raise KeyboardInterrupt

            monkeypatch.setattr(client, "create", stop)
        if case == "storage":
            def refuse(_meta):
                raise OSError("injected write failure")

            monkeypatch.setattr(writer, "publish_meta", refuse)
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            if case == "interrupt":
                with pytest.raises(KeyboardInterrupt):
                    session.submit("尚未完成")
            else:
                result = session.submit("尚未完成")
                if case == "storage":
                    assert result.text == "实时回复仍可读"
                    assert "会话保存失败" in capsys.readouterr().out
                else:
                    assert result.final_text is None
    reopened = ConversationStore(AgentHome(store.home.root))
    assert reopened.resume(entry.id, meta.id) == saved
    assert [row["question"] for row in reopened.history(entry.id, meta.id)] == ["前一轮"]


@pytest.mark.parametrize("failure", ["limit", "storage"])
def test_later_turn_continues_from_committed_context_in_same_process(managed, monkeypatch, failure):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False, max_turns=1)
    unsaved_reply = (response(tools=[("unfinished-call", "list_files", {})])
                     if failure == "limit" else response("实时显示的未保存答复"))
    client = FakeClient([response("答复 A"), unsaved_reply, response("现场通知"), response("答复 C")])

    def fail_save(_meta):
        raise OSError("injected save failure")

    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            assert session.submit("问题 A").text == "答复 A"
            before = writer.resume()
            with monkeypatch.context() as fault:
                if failure == "storage":
                    fault.setattr(writer, "publish_meta", fail_save)
                unfinished = session.submit("未保存的问题 B")
            if failure == "storage":
                assert unfinished.text == "实时显示的未保存答复"
            else:
                assert unfinished.status == "limit" and "unfinished-call" in str(session.history)
            assert writer.resume() == before

            session.components.teams.bus.send("reviewer", "lead", "only visible live", "result")
            assert session.poll_events().text == "现场通知"
            assert "未保存的问题 B" in str(client.calls[-1]["messages"])

            assert session.submit("问题 C").text == "答复 C"
            assert client.calls[-1]["messages"][:3] == [*before.messages, {"role": "user", "content": "问题 C"}]
            assert session.state.total_tokens == 60
    resumed = store.resume(entry.id, meta.id)
    assert resumed.messages == [
        *before.messages,
        {"role": "user", "content": "问题 C"},
        {"role": "assistant", "content": [{"type": "text", "text": "答复 C"}]},
    ]
    assert [(row["question"], row["answer"]) for row in store.history(entry.id, meta.id)] == [
        ("问题 A", "答复 A"), ("问题 C", "答复 C"),
    ]


@pytest.mark.parametrize("running", [True, False])
def test_complete_ordinary_reply_checkpoints_with_background_but_notification_does_not(managed, monkeypatch, running):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False)
    client = FakeClient([response("等待后台结果"), response("通知已处理")])
    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            background = session.components.background
            monkeypatch.setattr(background, "has_running", lambda: running)
            monkeypatch.setattr(background, "has_pending", lambda: not running)
            assert session.submit("后台任务开始").text == "等待后台结果"
            saved = writer.resume()
            assert saved.messages[-1]["content"][0]["text"] == "等待后台结果"
            session.components.teams.bus.send("reviewer", "lead", "checks pass", "result")
            assert session.poll_events().text == "通知已处理"
            assert writer.resume() == saved
    assert [row["answer"] for row in store.history(entry.id, meta.id)] == ["等待后台结果"]


def test_goal_that_defers_for_background_does_not_checkpoint(managed, monkeypatch):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False)
    with store.writer(entry.id, meta.id) as writer:
        client = FakeClient([response("目标仍在执行")])
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            monkeypatch.setattr(session.components.background, "has_running", lambda: True)
            result = session.submit("/goal 等待后台结果")
            assert result.status == "defer" and result.final_text is None
    assert store.history(entry.id, meta.id) == []


def test_failed_notification_survives_rollback_to_managed_checkpoint(managed):
    store, entry, meta, storage = managed
    settings = Settings(storage.workspace, model="offline", enable_memory=False)
    client = FakeClient([response("已保存的答复"), ValueError("uncommitted ordinary turn"),
                         ValueError("failed notification"), response("处理先前通知")])
    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            assert session.submit("已保存的问题").final_text == "已保存的答复"
            assert session.submit("未保存的问题").status == "error"
            session.components.teams.bus.send("alice", "lead", "retained team result")
            assert session.poll_events().status == "error"
            assert session.poll_events() is None
            assert session.submit("重试").final_text == "处理先前通知"
    messages = client.calls[-1]["messages"]
    assert "未保存的问题" not in str(messages)
    assert str(messages).count("retained team result") == 1
