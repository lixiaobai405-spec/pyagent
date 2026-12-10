from dataclasses import replace
from pathlib import Path
import os
import sys
import tempfile

import pytest

from conftest import FakeClient
from python_agent import cli, memory_cli as memory_commands
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft


@pytest.fixture
def memory_cli(tmp_path, monkeypatch):
    workspace = tmp_path / "工作区 with spaces"
    workspace.mkdir()
    home = AgentHome(tmp_path / "home")
    storage = WorkspaceStorage(home, workspace)
    store = MemoryStore(workspace / ".memory", storage=storage)
    base = ["--agent-home", str(home.root), "--workspace", str(workspace), "--trace", "off"]

    def run(*args, inputs=()):
        terminal = iter(inputs)

        def read(prompt):
            item = next(terminal)
            return item(prompt) if callable(item) else item

        monkeypatch.setattr("builtins.input", read)
        return cli.main([*base, *args])

    return storage, store, run


@pytest.fixture
def no_live_cli(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("offline memory command accessed live model settings or a client")

    monkeypatch.setattr(cli, "run_live", unexpected)
    monkeypatch.setattr(cli.Settings, "load", unexpected)
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=unexpected))


@pytest.fixture
def interactive_cli(memory_cli, tmp_path, monkeypatch):
    storage, store, run = memory_cli
    client = FakeClient([])
    client.close = lambda: None
    monkeypatch.setenv("LLM_API_KEY", "offline-test-key")
    monkeypatch.setenv("LLM_MODEL", "offline-test-model")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))

    def interact(*inputs, args=()):
        assert run("--env-file", str(tmp_path / "absent.env"), "--no-memory", *args, inputs=inputs) == 0
        assert client.calls == []

    return storage, store, interact


def legacy_file(storage):
    path = storage.write_dir("memory") / "旧 测试.md"
    path.write_bytes(MemoryDraft("旧记录", "project", "旧摘要", "旧正文\r\n\r\n    代码").to_document().encode("utf-8"))
    return path


def test_offline_memory_list_leaves_empty_workspace_unregistered(memory_cli, no_live_cli, capsys):
    storage, _, run = memory_cli

    assert run("--memory", "list") == 0
    assert "记忆" in capsys.readouterr().out
    assert not storage.home.root.exists()
    assert not (storage.workspace / ".memory").exists()


def test_offline_memory_list_filters_and_show_reads_full_local_record(memory_cli, no_live_cli, tmp_path, capsys):
    storage, store, run = memory_cli
    primary, _ = store.create(MemoryDraft("开发命令", "project", "开发摘要", "第一行\n\n    保留缩进\n末尾"), via="auto")
    left, _ = store.create(MemoryDraft("来源甲", "reference", "摘要甲", "正文甲"), via="manual")
    right, _ = store.create(MemoryDraft("来源乙", "reference", "摘要乙", "正文乙"), via="manual")
    merged = store.merge(MemoryDraft("维护方式", "feedback", "维护摘要", "维护正文"),
                         expected_revisions={left.id: left.revision, right.id: right.revision})
    store.set_status(merged.id, "disabled", expected_revision=merged.revision)
    store.update(primary.id, replace(primary.draft, description="新版摘要"),
                 expected_revision=primary.revision, via="manual")
    other = tmp_path / "其他工作区"
    other.mkdir()

    assert run("--memory", "list") == 0
    output = capsys.readouterr().out
    assert primary.id in output and merged.id in output
    assert "新版摘要" in output and "feedback" in output
    assert "维护正文" not in output
    assert run("--memory", "list", "--status", "disabled") == 0
    output = capsys.readouterr().out
    assert merged.id in output and "disabled" in output and primary.id not in output
    assert run("--status", "active", "--memory", "list") == 0
    output = capsys.readouterr().out
    assert primary.id in output and "active" in output and merged.id not in output
    assert run("--memory", "show", primary.id) == 0
    output = capsys.readouterr().out
    assert "第一行\n\n    保留缩进\n末尾" in output
    assert "auto" in output and "manual" in output
    assert run("--memory", "show", merged.id) == 0
    output = capsys.readouterr().out
    assert left.id in output and right.id in output
    assert run("--memory", "show", primary.id, "--workspace", str(other)) == 2
    assert primary.id not in capsys.readouterr().out
    assert storage.home.lookup(other) is None


@pytest.mark.parametrize("args", [
    ("--status", "active"),
    ("--memory", "show", "missing", "--status", "active"),
    ("--memory", "list", "extra"),
    ("--memory", "add"),
    ("   /memory list",),
])
def test_invalid_offline_arguments_and_single_prompt_never_call_model(memory_cli, no_live_cli, args, capsys):
    storage, _, run = memory_cli
    assert run(*args) == 2
    assert "memory" in capsys.readouterr().err
    assert not storage.home.root.exists()


def test_legacy_query_and_cancel_are_read_only_then_upgrade_keeps_filename(memory_cli, no_live_cli, capsys):
    storage, store, run = memory_cli
    path = legacy_file(storage)
    before = path.read_bytes()

    assert run("--memory", "list") == 0
    output = capsys.readouterr().out
    assert path.name in output and "待分配 ID" in output
    assert run("--memory", "show", path.name) == 0
    assert "旧正文\n\n    代码" in capsys.readouterr().out

    def cancel(_):
        output = capsys.readouterr().out
        assert str(storage.workspace) in output and path.name in output
        return ""

    assert run("--memory", "upgrade", inputs=[cancel]) == 0
    assert "已取消" in capsys.readouterr().out
    assert path.read_bytes() == before
    assert set(path.parent.iterdir()) == {path}

    assert run("--memory", "upgrade", inputs=["y"]) == 0
    [saved] = store.snapshot()
    assert saved.id and saved.filename == path.name and saved.created_via == "legacy"
    assert saved.body == "旧正文\r\n\r\n    代码"
    assert saved.id in capsys.readouterr().out
    assert run("--memory", "upgrade") == 0
    assert "没有待分配" in capsys.readouterr().out
    assert store.snapshot() == (saved,)


def test_legacy_change_during_upgrade_prevents_commit(memory_cli, no_live_cli, capsys):
    storage, store, run = memory_cli
    path = legacy_file(storage)

    def change_after_preview(_):
        new_document = MemoryDraft("新标题", "feedback", "新摘要", "已另存的内容").to_document()
        path.write_text(new_document, encoding="utf-8")
        return "y"

    assert run("--memory", "upgrade", inputs=[change_after_preview]) == 2
    output = capsys.readouterr().out
    assert "提交冲突" in output and "已另存的内容" in output
    [saved] = store.snapshot()
    assert saved.id is None and saved.name == "新标题"
    assert store.read_memory_index() == ""


def test_interactive_read_and_invalid_commands_leave_empty_workspace_unregistered(interactive_cli, capsys):
    storage, _, interact = interactive_cli
    interact("/help", "/memory", "/memory list", "/memory show missing-id", "/memory list --status bad", "/quit",
             args=("--trace", "on"))

    output = capsys.readouterr().out
    assert output.count("/memory list") >= 2
    assert "没有符合条件的记忆" in output and "missing-id" in output
    assert not storage.home.root.exists()


def test_interactive_add_uses_configured_editor_and_keeps_markdown(interactive_cli, tmp_path, monkeypatch, capsys):
    storage, store, interact = interactive_cli
    draft = MemoryDraft("运行方式", "project", "本地工作", "第一段\n\n```powershell\n    Write-Host 你好\n```\n")
    document = draft.to_document().replace("\n", "\r\n").encode("utf-8-sig")
    editor = tmp_path / "fake editor.py"
    editor.write_text(
        "import sys\nfrom pathlib import Path\n"
        "assert sys.argv[1] == 'argument with spaces & >'\n"
        "draft = Path(sys.argv[2])\n"
        "assert b'type: project' in draft.read_bytes()\n"
        f"draft.write_bytes({document!r})\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VISUAL", f'"{sys.executable}" "{editor}" "argument with spaces & >"')
    monkeypatch.setenv("EDITOR", "not-used-editor")

    def confirm(_):
        output = capsys.readouterr().out
        assert str(storage.workspace) in output and "新增记忆预览" in output
        assert draft.body in output
        assert not storage.home.root.exists()
        return "y"

    interact("/memory add", confirm, "/memory list", "/quit")
    [saved] = store.snapshot()
    assert saved.draft == draft and saved.created_via == saved.updated_via == "manual"
    assert saved.status == "active" and saved.id in capsys.readouterr().out
    assert not list(tmp_path.glob("pyagent-memory-*/memory.md"))


def test_interactive_add_confirmation_and_disabled_record_dedup(interactive_cli, monkeypatch, capsys):
    storage, store, interact = interactive_cli
    document = MemoryDraft("相同标题", "project", "相同摘要", "相同正文")
    monkeypatch.setattr(memory_commands, "_open_editor", lambda path: path.write_text(document.to_document(), encoding="utf-8"))

    interact("/memory add", "", "/memory add", "Y", "/quit")
    assert not storage.home.root.exists()
    assert capsys.readouterr().out.count("已取消") == 2

    original, _ = store.create(document, via="auto")
    disabled = store.set_status(original.id, "disabled", expected_revision=original.revision)
    interact("/memory add", "y", "/quit")
    output = capsys.readouterr().out
    assert "已有相同记忆" in output and original.id in output
    assert store.snapshot() == (disabled,)


def test_interactive_edit_preserves_id_status_and_managed_history(interactive_cli, monkeypatch, capsys):
    storage, store, interact = interactive_cli
    saved, _ = store.create(MemoryDraft("原名称", "project", "原摘要", "原正文"), via="auto")
    edits = MemoryDraft("改名后", "feedback", "新摘要", "多行内容\n\n    原样代码")
    seen = []

    def edit(path):
        seen.append(path.read_text(encoding="utf-8"))
        path.write_bytes(edits.to_document().replace("\n", "\r\n").encode("utf-8"))

    monkeypatch.setattr(memory_commands, "_open_editor", edit)

    def verify_cancellation(_):
        assert store.get(saved.id).draft == saved.draft
        return "y"

    def verify_disabled_then_restore(_):
        assert store.get(saved.id).status == "disabled"
        return f"/memory restore {saved.id}"

    interact(f"/memory disable {saved.id}", f"/memory edit {saved.id}", "",
             f"/memory edit {saved.id}", verify_cancellation, "/memory list --status disabled",
             f"/memory show {saved.id}", verify_disabled_then_restore, "/quit", args=("--sessions", "new"))
    output = capsys.readouterr().out
    assert "已停用" in output and "已恢复" in output and "disabled" in output
    assert "已取消" in output and "编辑记忆预览" in output
    assert all(line in output for line in ("-原正文", "+多行内容", "+    原样代码"))
    assert all("原名称" in text and "status" not in text and saved.id not in text for text in seen)
    [updated] = store.snapshot()
    assert updated.id == saved.id and updated.draft == edits and updated.status == "active"
    assert updated.created_via == "auto" and updated.updated_via == "manual"
    history = ConversationStore(storage.home)
    workspace = storage.workspace_entry()
    assert not any(history.history(workspace.id, session.id) for session in history.sessions(workspace.id))


def test_interactive_edit_conflict_keeps_raw_draft_and_displays_latest(interactive_cli, tmp_path, monkeypatch, capsys):
    _, store, interact = interactive_cli
    saved, _ = store.create(MemoryDraft("端口", "project", "当前端口", "启动 8000"), via="auto")
    editor_draft = replace(saved.draft, body="启动 8001\n\n    包含原样缩进")
    raw_draft = editor_draft.to_document().replace("\n", "\r\n").encode("utf-8-sig")

    def change_after_preview(_):
        assert "启动 8001" in capsys.readouterr().out
        store.update(saved.id, replace(saved.draft, body="已经改成 8002"), expected_revision=saved.revision, via="auto")
        return "y"

    monkeypatch.setattr(memory_commands, "_open_editor", lambda path: path.write_bytes(raw_draft))
    interact(f"/memory edit {saved.id}", change_after_preview, "/quit")
    [draft] = tmp_path.glob("pyagent-memory-conflict-*/memory.md")
    assert draft.read_bytes() == raw_draft
    output = capsys.readouterr().out
    assert "当前已保存的版本" in output and "已经改成 8002" in output
    assert str(draft) in output and store.get(saved.id).body == "已经改成 8002"


def test_interactive_edit_ignores_editor_only_line_ending_changes(interactive_cli, monkeypatch, capsys):
    _, store, interact = interactive_cli
    original, _ = store.create(MemoryDraft("行尾", "project", "换行格式", "第一行\n    第二行"), via="auto")

    def resave(path):
        path.write_bytes(path.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8-sig"))

    monkeypatch.setattr(memory_commands, "_open_editor", resave)
    interact(f"/memory edit {original.id}", "/quit")
    assert "草稿没有变化" in capsys.readouterr().out
    assert store.snapshot() == (original,)


def test_offline_memory_detail_strips_terminal_controls_without_modifying_body(memory_cli, no_live_cli, capsys):
    _, store, run = memory_cli
    raw = "正文\n\t保留缩进\n\x1b[2J末行"
    original, _ = store.create(MemoryDraft("终端显示", "project", "控制字符", raw), via="manual")
    assert run("--memory", "show", original.id) == 0
    assert "正文\n\t保留缩进\n末行" in capsys.readouterr().out
    assert store.get(original.id).body == raw


@pytest.mark.parametrize("status", ["active", "disabled"])
def test_interactive_delete_rechecks_preview_revision_and_supports_both_statuses(interactive_cli, capsys, status):
    storage, store, interact = interactive_cli
    saved, _ = store.create(MemoryDraft("待删除", "project", "待删除摘要", "待删除正文"), via="manual")
    saved = store.set_status(saved.id, status, expected_revision=saved.revision)
    path = store.memory_path(saved.filename)

    def compete(_):
        output = capsys.readouterr().out
        assert all(value in output for value in (str(storage.workspace), saved.id, status, "待删除摘要"))
        store.update(saved.id, replace(saved.draft, body="新版正文"), expected_revision=saved.revision, via="auto")
        return "y"

    def confirm_latest(_):
        assert store.get(saved.id).body == "新版正文"
        assert "提交冲突" in capsys.readouterr().out
        return "y"

    command = f"/memory delete {saved.id}"
    interact(command, "", command, compete, command, confirm_latest, "/quit")
    assert "已永久删除" in capsys.readouterr().out
    assert not path.exists() and store.get(saved.id) is None
    assert "待删除摘要" not in store.read_memory_index()


def test_invalid_draft_and_missing_editor_keep_interactive_session_open(interactive_cli, monkeypatch, capsys):
    storage, _, interact = interactive_cli
    with monkeypatch.context() as patch:
        patch.setattr(memory_commands, "_open_editor", lambda path: path.write_bytes(b"\xff"))
        interact("/memory add", "/memory list", "/quit")
    monkeypatch.setenv("VISUAL", "a-nonexistent-editor-4ce34e947f")
    interact("/memory add", "/memory list", "/quit")

    output = capsys.readouterr().out
    assert "草稿格式无效" in output and "编辑器启动或运行失败" in output
    assert output.count("没有符合条件的记忆") == 2
    assert not storage.home.root.exists()


@pytest.mark.skipif(os.name != "nt", reason="Tests the Windows editor launcher fallback")
def test_windows_editor_launch_can_return_before_the_user_saves(interactive_cli, monkeypatch):
    _, store, interact = interactive_cli
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    paths = []

    def launch(args, *, check):
        assert Path(args[0]).name == "notepad.exe" and len(args) == 2 and check
        paths.append(Path(args[1]))

    draft = MemoryDraft("记事本", "project", "延迟保存", "已保存的正文")

    def save_later(prompt):
        assert "回车预览" in prompt
        [path] = paths
        path.write_bytes(draft.to_document().encode("utf-8"))
        return ""

    monkeypatch.setattr(memory_commands.subprocess, "run", launch)
    interact("/memory add", save_later, "y", "/quit")
    [saved] = store.snapshot()
    assert saved.draft == draft


def test_direct_session_submit_keeps_memory_command_local(make_session):
    session = make_session([])

    result = session.submit("/memory list")

    assert result.status == "status" and "--memory list" in result.text
    assert session.history == [] and session.state.total_tokens == 0
