from dataclasses import replace
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from conftest import FakeClient, response
from python_agent.cli import main
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.attachment_store import AttachmentStore
from python_agent.mechanisms.attachments import AttachmentRef, load_clipboard_attachment
from python_agent.mechanisms.conversations import ConversationStore


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = AgentHome(tmp_path / "home")
    env = tmp_path / "offline.env"
    env.write_text("LLM_MODEL=mimo-v2.6-flash\nLLM_API_KEY=offline-fake-key\n"
                   "LLM_BASE_URL=https://api.xiaomimimo.com/anthropic\n", encoding="utf-8")
    monkeypatch.setenv("TEST_ATTACHMENT_OPENAI_KEY", "offline-key")
    home.root.mkdir()
    (home.root / "models.toml").write_text(
        '[providers.openai]\nprotocol="openai_responses"\nbase_url="https://api.openai.com/v1"\n'
        'proxy_url="http://127.0.0.1:7890"\ncredential={env="TEST_ATTACHMENT_OPENAI_KEY"}\n'
        '[models.openai-sol-62]\nprovider="openai"\nmodel="gpt-6.2-sol"\n'
        '[providers.mimo]\nprotocol="anthropic"\nbase_url="https://api.xiaomimimo.com/anthropic"\n'
        'credential={env="TEST_ATTACHMENT_OPENAI_KEY"}\n'
        '[models.mimo]\nprovider="mimo"\nmodel="mimo-v2.6-flash"\n', encoding="utf-8")
    client = FakeClient([response("first", tools=[("read", "read_file", {"path": "fixture.txt"})]),
                         response("first answer"), response("follow-up"), response("summary"),
                         response("after compact"), response("reused"), response("other")])
    client.close = lambda: None
    openai_calls = []

    def openai_create(**request):
        openai_calls.append(request)
        return {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "OpenAI offline answer"}]}]}

    openai = SimpleNamespace(responses=SimpleNamespace(create=openai_create), close=lambda: None)
    for protocol, sdk in (("anthropic", client), ("openai_responses", openai)):
        monkeypatch.setitem(PROVIDERS, protocol, replace(PROVIDERS[protocol], create_client=lambda _, sdk=sdk: sdk))
    (workspace / "fixture.txt").write_text("tool fixture content", encoding="utf-8")

    def interact(inputs, *args):
        choices = iter(inputs)

        def ask(_prompt):
            item = next(choices)
            return item() if callable(item) else item

        monkeypatch.setattr("builtins.input", ask)
        return main(["--workspace", str(workspace), "--agent-home", str(home.root), "--no-memory",
                     "--env-file", str(env), "--trace", "off", *args])

    return workspace, home, client.calls, openai_calls, interact


def image_count(request):
    return sum(block["type"] == "image" for message in request["messages"]
               for block in (message["content"] if isinstance(message["content"], list) else []))


def test_attachment_draft_tool_turn_resume_compact_and_reuse(terminal, monkeypatch, capsys):
    workspace, home, calls, _, interact = terminal
    outer_log = workspace.parent / "external log.txt"
    outer_log.write_text("omit\n选中快照内容\nomit\n", encoding="utf-8")
    photo = workspace / "photo.png"
    Image.new("RGB", (4, 3), "orange").save(photo)
    monkeypatch.setattr("python_agent.attachment_cli.load_clipboard_attachment",
                        lambda: load_clipboard_attachment(lambda: Image.new("RGB", (3, 2), "purple")))

    def submit_question():
        assert calls == []
        return "请分析附件"

    assert interact(["/attach --clipboard", "/attach --clipboard", "/attach --clipboard", "/attach --clipboard",
                     "", "/help", "/attach --remove 2", '/attach "photo.png"',
                     f'/attach "{outer_log}" --lines 2-2', "/attach --list", submit_question, "/quit"],
                    "--model", "mimo", "--sessions", "new") == 0
    assert [image_count(request) for request in calls] == [3, 3]
    assert all("选中快照内容" in json.dumps(request, ensure_ascii=False) for request in calls)
    output = capsys.readouterr().out
    assert "最多 3 张" in output and "请填写" in output and "4 | external log.txt" in output
    outer_log.write_text("changed after send", encoding="utf-8")
    photo.unlink()

    store = ConversationStore(home)
    entry = home.lookup(workspace)
    session, = store.sessions(entry.id)
    saved, = store.history(entry.id, session.id)
    assert [item["name"] for item in saved["attachments"]] == [
        "clipboard.png", "clipboard.png", "photo.png", "external log.txt",
    ]
    assert str(outer_log) not in json.dumps(saved, ensure_ascii=False)
    assert interact([], "--sessions", "history", session.id) == 0
    assert "附件 3 | photo.png" in capsys.readouterr().out
    assert interact(["追问原图", "/compact", "/quit"], "--sessions", "continue") == 0
    assert image_count(calls[2]) == 3
    assert "选中快照内容" in json.dumps(calls[2], ensure_ascii=False)
    assert image_count(calls[3]) == 0
    assert "photo.png" in json.dumps(calls[3], ensure_ascii=False)
    assert "选中快照内容" not in json.dumps(calls[3], ensure_ascii=False)
    assert interact(["压缩后续接", "/attach --reuse 1:3", "重新看图", "/quit"], "--sessions", "continue") == 0
    assert [image_count(request) for request in calls[-2:]] == [0, 1]
    assert all(request["model"] == "mimo-v2.6-flash" for request in calls)


def test_missing_snapshot_skip_is_one_turn_and_cross_model_preview_carries_only_text(terminal, capsys):
    workspace, home, calls, openai_calls, interact = terminal
    file = workspace / "sensitive.txt"
    file.write_text("synthetic private attachment", encoding="utf-8")
    assert interact(['/attach "sensitive.txt"', "保存问答", "/quit"], "--model", "mimo", "--sessions", "new") == 0
    entry = home.lookup(workspace)
    store = ConversationStore(home)
    session, = store.sessions(entry.id)
    row, = store.history(entry.id, session.id)
    ref = AttachmentRef.from_dict(row["attachments"][0])
    directory = store.attachment_directory(entry.id, session.id)
    snapshot = directory / ref.attachment_id
    raw = snapshot.read_bytes()
    snapshot.write_bytes(raw[:-1] + b"?")
    assert not AttachmentStore(directory).available(ref)
    assert interact([], "--sessions", "history", session.id) == 0
    assert "快照缺失" in capsys.readouterr().out
    assert interact(["取消的问答", "", "跳过的问答", "y", "再次取消", "n", "/model use openai-sol-62",
                     "1", "y", "目标模型问答", "/quit"], "--sessions", "continue") == 0
    assert len(calls) == 3
    assert "本轮跳过" in json.dumps(calls[-1], ensure_ascii=False)
    assert "synthetic private attachment" not in json.dumps(calls[-1], ensure_ascii=False)
    assert "原轮次附件（仅带入问答正文） | sensitive.txt" in capsys.readouterr().out
    request, = openai_calls
    assert request["input"][0] == {"role": "user", "content": "保存问答"}
    assert "sensitive.txt" not in json.dumps(request, ensure_ascii=False)
    snapshot.write_bytes(raw)
    assert interact(["修复后的问答", "/quit"], "--sessions", "open", session.id) == 0
    assert "synthetic private attachment" in json.dumps(calls[-1], ensure_ascii=False)


def test_cancel_missing_attachment_confirmation_then_skip_only_for_the_tool_turn(terminal, monkeypatch, capsys):
    workspace, home, _, _, interact = terminal
    client = FakeClient([response("saved"), response(tools=[("read", "read_file", {"path": "fixture.txt"})]),
                         response("tool answer"), response("restored answer")])
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    (workspace / "missing.txt").write_text("missing snapshot marker", encoding="utf-8")
    (workspace / "kept.txt").write_text("available snapshot marker", encoding="utf-8")
    assert interact(["/attach missing.txt", "/attach kept.txt", "先保存", "/quit"],
                    "--model", "mimo", "--sessions", "new") == 0
    entry = home.lookup(workspace)
    store = ConversationStore(home)
    session, = store.sessions(entry.id)
    row, = store.history(entry.id, session.id)
    snapshot = store.attachment_directory(entry.id, session.id) / row["attachments"][0]["attachment_id"]
    original = snapshot.read_bytes()
    snapshot.unlink()

    def cancel():
        assert len(client.calls) == 1
        raise KeyboardInterrupt

    assert interact(["取消发送", cancel, "/attach --list", "跳过后调用工具", "y", "/quit"],
                    "--sessions", "continue") == 0
    output = capsys.readouterr().out
    assert "已取消发送。" in output
    assert "没有待发送附件。" in output
    assert len(client.calls) == 3
    for request in client.calls[1:]:
        payload = json.dumps(request, ensure_ascii=False)
        assert "本轮跳过" in payload and "available snapshot marker" in payload
        assert "missing snapshot marker" not in payload and "取消发送" not in payload
    assert any(block["type"] == "tool_result" and block["tool_use_id"] == "read"
               for message in client.calls[2]["messages"] if isinstance(message["content"], list)
               for block in message["content"])
    assert [row["question"] for row in store.history(entry.id, session.id)] == ["先保存", "跳过后调用工具"]

    snapshot.write_bytes(original)
    assert interact(["快照已恢复", "/quit"], "--sessions", "continue") == 0
    restored = json.dumps(client.calls[-1], ensure_ascii=False)
    assert "missing snapshot marker" in restored and "available snapshot marker" in restored
    assert "本轮跳过" not in restored


@pytest.mark.parametrize("failure", [RuntimeError("synthetic failure"), KeyboardInterrupt()])
def test_failed_or_interrupted_send_keeps_draft_and_only_commits_success(
        terminal, monkeypatch, capsys, failure):
    workspace, home, _, _, interact = terminal
    client = FakeClient([failure, response("retry answer")])
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    file = workspace / "retry.txt"
    file.write_text("immutable draft", encoding="utf-8")

    def retry():
        file.write_text("source changed after failure", encoding="utf-8")
        return "retry question"

    assert interact(["/attach retry.txt", "first question", "/attach --list", retry, "/attach --list", "/quit"],
                    "--model", "mimo", "--sessions", "new") == 0
    assert len(client.calls) == 2
    assert all("immutable draft" in str(request["messages"]) for request in client.calls)
    assert "没有待发送附件" in capsys.readouterr().out
    entry = home.lookup(workspace)
    store = ConversationStore(home)
    session, = store.sessions(entry.id)
    row, = store.history(entry.id, session.id)
    assert row["question"] == "retry question" and len(row["attachments"]) == 1
    assert len(list(store.attachment_directory(entry.id, session.id).iterdir())) == 1


def test_rebuild_preserves_pending_draft_and_previews_saved_attachment_names(terminal, monkeypatch, capsys):
    workspace, home, _, _, interact = terminal
    client = FakeClient([response("first answer"), response("after rebuild")])
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    (workspace / "saved.txt").write_text("previous snapshot", encoding="utf-8")
    (workspace / "pending.txt").write_text("pending draft input", encoding="utf-8")
    assert interact(["/attach saved.txt", "first question", "/attach pending.txt",
                     "/context rebuild --keep 1", "y", "/attach --list", "new question", "/quit"],
                    "--model", "mimo", "--sessions", "new") == 0
    output = capsys.readouterr().out
    assert "原轮次附件（仅带入问答正文） | saved.txt" in output
    assert "待发送附件 1 项 · 目标模型 mimo-v2.6-flash" in output
    _, rebuilt = client.calls
    assert rebuilt["messages"][0] == {"role": "user", "content": "first question"}
    assert "pending draft input" in str(rebuilt["messages"])
    assert "previous snapshot" not in str(rebuilt["messages"])
    store = ConversationStore(home)
    entry = home.lookup(workspace)
    sessions = store.sessions(entry.id)
    target, = [meta for meta in sessions if meta.baseline_at]
    row, = store.history(entry.id, target.id)
    assert [ref["name"] for ref in row["attachments"]] == ["pending.txt"]


def test_successful_reply_with_failed_save_does_not_consume_the_attachment(terminal, monkeypatch, capsys):
    workspace, home, _, _, interact = terminal
    client = FakeClient([response("first answer"), response("retry answer")])
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    (workspace / "saved.txt").write_text("original contents", encoding="utf-8")
    real_writer = ConversationStore.writer

    def writer(store, *args, **kwargs):
        context = real_writer(store, *args, **kwargs)

        from contextlib import contextmanager

        @contextmanager
        def fail_once():
            with context as active:
                original = active.save_turn

                def save(**turn):
                    if turn["question"] == "first":
                        raise OSError("synthetic save failure")
                    original(**turn)

                monkeypatch.setattr(active, "save_turn", save)
                yield active

        return fail_once()

    monkeypatch.setattr(ConversationStore, "writer", writer)
    assert interact(["/attach saved.txt", "first", "/attach --list", "retry", "/quit"],
                    "--model", "mimo", "--sessions", "new") == 0
    output = capsys.readouterr().out
    assert "first answer" in output and "会话保存失败" in output
    assert all("original contents" in str(request["messages"]) for request in client.calls)
    entry = home.lookup(workspace)
    store = ConversationStore(home)
    session, = store.sessions(entry.id)
    row, = store.history(entry.id, session.id)
    assert row["question"] == "retry" and len(row["attachments"]) == 1
