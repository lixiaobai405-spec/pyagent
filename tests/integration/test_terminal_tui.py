import asyncio
from dataclasses import replace
import os
import sys
import traceback
from types import SimpleNamespace

import pytest

from conftest import FakeClient, response
from python_agent.cli import main
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.mechanisms.attachments import load_clipboard_attachment
from python_agent.session_cli import model_identity

pytest.importorskip("textual")

from textual.widgets import Input, Static
from python_agent.infrastructure.tui import RequestScreen, TerminalApp
from python_agent.infrastructure.tui_steps import ChatTurn


async def observed(pilot, condition):
    for _ in range(120):
        value = condition()
        if value:
            return value
        await pilot.pause(0.025)
    pytest.fail(f"Timed out waiting for {condition}")


async def send_chat(app, pilot, message):
    await observed(pilot, lambda: app.channel.pending and app.channel.pending.kind == "chat")
    app.draft.value = message
    app.draft.focus()
    await pilot.press("enter")


def run_tui(monkeypatch, args, responses, scenario, *, native=False):
    client = FakeClient(responses)
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    original = TerminalApp.run

    def drive(app):
        if native:
            async def native_scenario(pilot):
                assert os.environ.get("WT_SESSION") and sys.stdin.isatty() and sys.stdout.isatty()
                assert type(app._driver).__name__ == "WindowsDriver"
                await scenario(app, pilot)

            return original(app, auto_pilot=native_scenario)

        async def headless():
            async with app.run_test(size=(90, 27)) as pilot:
                await scenario(app, pilot)
                await observed(pilot, lambda: app.return_code is not None)
            return app.return_code

        try:
            return asyncio.run(headless())
        except Exception:
            pytest.fail(traceback.format_exc())

    with monkeypatch.context() as patch:
        patch.setattr(TerminalApp, "run", drive)
        if not native:
            patch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
            patch.setattr("sys.stdout.isatty", lambda: True)
        assert main(["--tui", *args]) == 0
    return client


def setup_workspace(root):
    workspace = root / "project"
    workspace.mkdir()
    env = root / "offline.env"
    env.write_text("LLM_MODEL=offline-model\nLLM_API_KEY=offline-fake-key\n", encoding="utf-8")
    home = root / "home"
    args = ["--workspace", str(workspace), "--env-file", str(env), "--agent-home", str(home), "--no-memory"]
    return workspace, home, args


@pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard actions")
def test_screenshot_keys_button_and_text_paste_share_the_attachment_draft(tmp_path, monkeypatch):
    from PIL import Image
    from textual._xterm_parser import XTermParser
    from python_agent.infrastructure import clipboard
    from python_agent.infrastructure.tui_console import TuiConsole

    workspace, _home, args = setup_workspace(tmp_path)
    (tmp_path / "offline.env").write_text(
        "LLM_MODEL=mimo-v2.6-flash\nLLM_API_KEY=offline-fake-key\n"
        "LLM_BASE_URL=https://api.xiaomimimo.com/anthropic\n", encoding="utf-8")
    image_path = workspace / "local picture.jpg"
    Image.new("RGB", (4, 4), "green").save(image_path)
    reads = []
    notices = []
    show = TuiConsole.print

    def record_notice(console, text):
        notices.append(text)
        show(console, text)

    monkeypatch.setattr(TuiConsole, "print", record_notice)

    def image():
        reads.append(len(reads))
        return Image.new("RGB", (4, 4), (200, 40 * reads[-1], 0))

    monkeypatch.setattr("python_agent.attachment_cli.load_clipboard_attachment",
                        lambda: load_clipboard_attachment(image))
    monkeypatch.setattr(clipboard, "read_clipboard_image", lambda: None)
    monkeypatch.setattr(clipboard, "read_clipboard_text", lambda: "粘贴文字")

    native = os.environ.get("PYAGENT_TEST_TUI_NATIVE") == "1"

    def send_terminal_key(app, sequence):
        if native:
            from ctypes import POINTER, WinDLL, byref
            from ctypes.wintypes import BOOL, DWORD, HANDLE, LPDWORD
            from textual.drivers.win32 import INPUT_RECORD

            kernel = WinDLL("kernel32")
            kernel.GetStdHandle.argtypes = (DWORD,)
            kernel.GetStdHandle.restype = HANDLE
            kernel.WriteConsoleInputW.argtypes = (HANDLE, POINTER(INPUT_RECORD), DWORD, LPDWORD)
            kernel.WriteConsoleInputW.restype = BOOL
            records = (INPUT_RECORD * len(sequence))()
            for record, char in zip(records, sequence):
                record.EventType = 1
                record.Event.KeyEvent.bKeyDown = True
                record.Event.KeyEvent.wRepeatCount = 1
                record.Event.KeyEvent.uChar.UnicodeChar = char
            written = DWORD()
            assert kernel.WriteConsoleInputW(kernel.GetStdHandle(-10), records, len(records), byref(written))
            assert written.value == len(records)
            return
        for key in XTermParser(lambda: False).feed(sequence):
            app.post_message(key)

    async def scenario(app, pilot):
        await observed(pilot, lambda: app.channel.pending and app.channel.pending.kind == "chat")
        app.draft.value = "先保留正文"
        app.draft.focus()
        send_terminal_key(app, "\x1b[118;7u")
        await observed(pilot, lambda: len(app._attachment_lines) == 2)
        assert app.draft.value == "先保留正文" and app.focused is app.draft
        await send_chat(app, pilot, "/help")
        command_turn = await observed(
            pilot, lambda: next((turn for turn in app.live.query(ChatTurn) if "/help" in turn.question), None))
        assert command_turn.question == "你  /help"
        assert len(app._attachment_lines) == 2
        await pilot.click("#paste-screenshot")
        await observed(pilot, lambda: len(app._attachment_lines) == 3)
        await send_chat(app, pilot, '/attach "local picture.jpg"')
        await observed(pilot, lambda: len(app._attachment_lines) == 4)
        send_terminal_key(app, "\x1b[118;7u")
        await observed(pilot, lambda: len(reads) == 3)
        assert len(app._attachment_lines) == 4
        await send_chat(app, pilot, "/attach --remove 2")
        await observed(pilot, lambda: len(app._attachment_lines) == 3)
        monkeypatch.setattr(clipboard, "read_clipboard_image", image)
        send_terminal_key(app, "\x1b[118;5u")
        await observed(pilot, lambda: len(app._attachment_lines) == 4)
        monkeypatch.setattr(clipboard, "read_clipboard_image", lambda: None)
        monkeypatch.setattr(clipboard, "read_clipboard_text", lambda: None)
        send_terminal_key(app, "\x1b[118;5u")
        await observed(pilot, lambda: any("剪贴板中没有可粘贴" in notice for notice in notices))
        assert len(app._attachment_lines) == 4
        monkeypatch.setattr(clipboard, "read_clipboard_text", lambda: "粘贴文字")
        send_terminal_key(app, "\x1b[118;5u")
        await observed(pilot, lambda: app.draft.value == "粘贴文字")
        await pilot.press("enter")
        await observed(pilot, lambda: not app._attachment_lines and app.channel.pending
                       and app.channel.pending.kind == "chat")
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, [*args, "--tui-clipboard-ctrl-v"], [response("offline")], scenario,
                     native=native)
    request, = client.calls
    parts = request["messages"][0]["content"]
    assert parts[0]["text"] == "粘贴文字"
    assert [part["source"]["media_type"] for part in parts[1:]] == ["image/png", "image/jpeg", "image/png"]


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("PYAGENT_TEST_TUI_MANUAL_CLIPBOARD") != "1",
                    reason="opt-in physical-key and system-clipboard test")
def test_manual_screenshot_shortcut_in_windows_terminal(tmp_path, monkeypatch):
    from base64 import b64decode
    from io import BytesIO

    from PIL import Image

    _, _, args = setup_workspace(tmp_path)
    (tmp_path / "offline.env").write_text(
        "LLM_MODEL=mimo-v2.6-flash\nLLM_API_KEY=offline-fake-key\n"
        "LLM_BASE_URL=https://api.xiaomimimo.com/anthropic\n", encoding="utf-8")
    question = "离线键位验收 · 剪贴板有截图时请按 Ctrl+Alt+V"

    async def scenario(app, pilot):
        await observed(pilot, lambda: app.channel.pending and app.channel.pending.kind == "chat")
        app.draft.value = question
        app.draft.focus()
        deadline = asyncio.get_running_loop().time() + 120
        while len(app._attachment_lines) != 2:
            if asyncio.get_running_loop().time() >= deadline:
                pytest.fail("两分钟内未收到截图。请检查剪贴板和 Windows Terminal 键位。")
            await pilot.pause(0.1)
        assert app.draft.value == question
        await pilot.press("enter")
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, [*args, "--trace", "off"], [response("offline")], scenario, native=True)
    request, = client.calls
    parts = request["messages"][0]["content"]
    assert [part["type"] for part in parts] == ["text", "image"]
    assert parts[0]["text"] == question
    source = parts[1]["source"]
    assert source["media_type"] == "image/png"
    with Image.open(BytesIO(b64decode(source["data"]))) as image:
        assert image.format == "PNG"
        image.verify()


def approval_and_reopen(monkeypatch, tmp_path, *, native=False):
    workspace, home, args = setup_workspace(tmp_path)
    marker = workspace / "approval.txt"
    prefix = "Add-Content -LiteralPath 'approval.txt' -Value 'once';" if os.name == "nt" else "echo once >> approval.txt;"
    first = prefix + ("1..25 | ForEach-Object { Write-Output \"first-$_\" }" if os.name == "nt"
                      else 'for i in $(seq 1 25); do echo "first-$i"; done')
    second = "Write-Output 'second-unique'" if os.name == "nt" else "echo second-unique"

    async def create(app, pilot):
        await send_chat(app, pilot, "第一轮")
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen))
        assert not marker.exists()
        assert app.focused.id == "request-answer" and app.screen.request.label.endswith(first)
        app.draft.value = "还没发送"
        await pilot.press("y", "enter")
        await observed(pilot, marker.exists)
        await observed(pilot, lambda: app.channel.pending and app.channel.pending.kind == "chat")
        assert app.draft.value == "还没发送"
        await send_chat(app, pilot, "第二轮")
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen))
        await pilot.press("y", "enter")
        await send_chat(app, pilot, "/quit")

    run_tui(monkeypatch, [*args, "--sessions", "new", "TUI regression"], [
        response(tools=[("first", "bash", {"command": first})]), response("一完成"),
        response(tools=[("second", "bash", {"command": second})]), response("二完成"),
    ], create, native=native)
    assert marker.read_text(encoding="utf-8").splitlines() == ["once"]

    store = ConversationStore(AgentHome(home))
    entry = store.home.lookup(workspace)
    sessions = store.sessions(entry.id)
    assert len(sessions) == 1
    session_id = sessions[0].id
    turn_ids = [row["turn_id"] for row in store.history(entry.id, session_id)]

    async def reopen(app, pilot):
        turns = await observed(pilot, lambda: list(app.saved.query(ChatTurn)))
        assert [turn.run_id for turn in turns] == turn_ids
        await observed(pilot, lambda: turns[0].steps and turns[1].steps)
        first_step, second_step = turns[0].steps[1], turns[1].steps[1]
        assert first_step.mode == second_step.mode == "folded"
        first_step.heading.focus()
        await pilot.press("enter")
        await observed(pilot, lambda: not first_step.data.summary_only)
        assert first_step.data.lines == [f"first-{row}" for row in range(1, 26)]
        await pilot.press("tab")
        assert app.focused is first_step.output
        assert first_step.output.size.height <= min(12, app.chat.content_region.height // 2)
        second_step.heading.focus()
        await pilot.press("right")
        await observed(pilot, lambda: not second_step.data.summary_only)
        assert second_step.data.lines == ["second-unique"]
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, [*args, "--sessions", "open", session_id], [], reopen, native=native)
    assert client.calls == []
    assert marker.read_text(encoding="utf-8").splitlines() == ["once"]


def test_terminal_tui_approves_real_shell_and_reopens_steps(monkeypatch, tmp_path):
    approval_and_reopen(monkeypatch, tmp_path, native=os.environ.get("PYAGENT_TEST_TUI_NATIVE") == "1")


def test_terminal_tui_denies_sensitive_shell_and_rejects_stale_reply(monkeypatch, tmp_path):
    workspace, _, args = setup_workspace(tmp_path)
    denied = "Set-Content denied.txt blocked" if os.name == "nt" else "echo blocked > denied.txt"
    sensitive = ("$token = 'fake-only-marker'; Set-Content sensitive.txt blocked" if os.name == "nt" else
                 "token='fake-only-marker'; echo blocked > sensitive.txt")

    async def scenario(app, pilot):
        await send_chat(app, pilot, "请求两个动作")
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen))
        stale = app.screen.request
        await pilot.press("escape")
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen) and app.screen.request is not stale
                       and len(app.screen.query("#request-label")) > 0)
        screen = app.screen
        assert screen.reveal and "fake-only-marker" not in screen.query_one("#request-label", Static).render().plain
        assert not app.channel.complete(stale, "y")
        reveal_input = screen.query_one(Input)
        await pilot.press("y", "enter")
        assert not screen.reveal and "fake-only-marker" in screen.query_one("#request-label", Static).render().plain
        assert not (workspace / "sensitive.txt").exists()
        # A queued repeat from the old input cannot answer the second prompt.
        screen.post_message(Input.Submitted(reveal_input, "y"))
        await pilot.pause()
        assert app.channel.pending is screen.request
        assert not (workspace / "sensitive.txt").exists()
        await pilot.press("ctrl+q")

    run_tui(monkeypatch, [*args, "--trace", "off"], [
        response(tools=[("denied", "bash", {"command": denied}), ("hidden", "bash", {"command": sensitive})]),
        response("两次都未获准"),
    ], scenario)
    assert not (workspace / "denied.txt").exists()
    assert not (workspace / "sensitive.txt").exists()


def test_terminal_tui_completion_keeps_user_turn_no_prompt(monkeypatch, tmp_path):
    workspace, _, args = setup_workspace(tmp_path)
    command = "Set-Content completed.txt yes" if os.name == "nt" else "echo yes > completed.txt"

    async def scenario(app, pilot):
        await send_chat(app, pilot, "/permissions no-prompt")
        await observed(pilot, lambda: app.channel.pending and app.channel.pending.kind == "chat")
        session = app.channel.session
        assert session.components.permissions.mode == "no-prompt"
        notifications = iter([["<task_notification>background fixture</task_notification>"], []])
        monkeypatch.setattr(session.components.background, "collect_results", lambda: next(notifications, []))
        await send_chat(app, pilot, "检查后台结果")
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, args, [response(tools=[("notify", "bash", {"command": command})]),
                                        response("已处理通知")], scenario)
    tool_result = next(block["content"] for message in client.calls[1]["messages"]
                       if isinstance(message["content"], list) for block in message["content"]
                       if block["type"] == "tool_result" and block["tool_use_id"] == "notify")
    assert tool_result.startswith("Exit code: 0")
    assert (workspace / "completed.txt").read_text().strip() == "yes"


def test_terminal_tui_legacy_missing_and_conflicting_history(monkeypatch, tmp_path):
    workspace, root, args = setup_workspace(tmp_path)
    home = AgentHome(root)
    store = ConversationStore(home)
    entry = home.register(workspace)
    session = store.create(entry.id, "旧记录", model_identity(Settings(workspace=workspace, model="offline-model")))
    legacy, missing, conflict = "1" * 32, "2" * 32, "3" * 32
    with store.writer(entry.id, session.id) as writer:
        for identifier in (legacy, missing, conflict):
            writer.save_turn(turn_id=identifier, question=identifier, answer="已提交的回复", messages=[])
    traces = TraceStore(workspace, storage=WorkspaceStorage(home, workspace))
    step = {"event": "tool_start", "step": 1, "tool": "bash", "target": "offline fixture"}
    traces.append(legacy, [{"event": "run_start", "source": "user"}, step,
                           {"event": "tool_output", "step": 1, "stream": "stderr", "text": "legacy local output"},
                           {"event": "tool_end", "step": 1, "status": "failed", "elapsed": 1.0, "exit_code": 1}])
    traces.append(conflict, [{"event": "run_start", "source": "user", "conversation_id": "4" * 32}, step])

    async def reopen(app, pilot):
        turns = await observed(pilot, lambda: list(app.saved.query(ChatTurn)))
        assert [turn.run_id for turn in turns] == [legacy, missing, conflict]
        await observed(pilot, lambda: all(turn.query_one(".turn-steps").children for turn in turns))
        assert turns[0].steps[1].mode == "preview"
        assert turns[0].steps[1].data.lines == ["[stderr] legacy local output"]
        assert all(not turn.steps for turn in turns[1:])
        assert all("无可用追踪" in turn.query_one(".turn-steps Static", Static).render().plain for turn in turns[1:])
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, [*args, "--sessions", "open", session.id], [], reopen)
    assert client.calls == []


def test_terminal_tui_keeps_interface_across_model_handoff(monkeypatch, tmp_path):
    workspace, root, args = setup_workspace(tmp_path)
    home = AgentHome(root)
    store = ConversationStore(home)
    entry = home.register(workspace)
    identity = model_identity(Settings(workspace=workspace, model="offline-model"))
    session = store.create(entry.id, "原聊天", identity)
    with store.writer(entry.id, session.id) as writer:
        writer.save_turn(turn_id="1" * 32, question="原提问", answer="原回答", messages=[])
    (root / "models.toml").write_text(
        '[models.alternate]\nprovider = "mimo"\nprotocol = "anthropic"\n'
        'model = "alternate-model"\nbase_url = "https://api.xiaomimimo.com/anthropic"\n'
        'credential = {env = "TEST_TUI_ALT_KEY"}\n', encoding="utf-8",
    )
    monkeypatch.setenv("TEST_TUI_ALT_KEY", "offline-test-key")

    async def scenario(app, pilot):
        original = await observed(pilot, lambda: app.current_console)
        await send_chat(app, pilot, "/model use alternate")
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen) and app.focused is not None)
        await pilot.press("enter")  # 沿用空选择，新会话不带入旧问答。
        await observed(pilot, lambda: isinstance(app.screen, RequestScreen)
                       and "确认切换" in app.screen.request.label and app.focused is not None)
        await pilot.press("y", "enter")
        await observed(pilot, lambda: app.current_console is not original)
        assert app.channel.session.components.settings.model == "alternate-model"
        await send_chat(app, pilot, "新会话提问")
        await send_chat(app, pilot, "/quit")

    client = run_tui(monkeypatch, [*args, "--sessions", "continue"], [response("新模型回答")], scenario)
    assert len(client.calls) == 1
    assert client.calls[0]["model"] == "alternate-model"
    assert len(store.sessions(entry.id)) == 2
