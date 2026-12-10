import json
import os
import shlex
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from conftest import FakeClient, response
from python_agent.cli import main
from python_agent.config import Settings
from python_agent.core.models import ToolCall
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.trace import runtime as trace_runtime
from python_agent.mechanisms.trace.history import TraceHistory
from python_agent.mechanisms.trace.runtime import TraceRecorder
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.session import AgentSession
from python_agent.tools.shell import ShellRunner


def python_command(source):
    args = [sys.executable, "-u", "-c", source]
    if os.name == "nt":
        return "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in args)
    return shlex.join(args)


def test_streams_both_pipes_before_exit_and_preserves_tool_result(tmp_path):
    # The child can exit successfully only after the renderer sees its output.
    def display(text):
        if text.endswith("[stderr] READY-ERR"):
            (tmp_path / "seen").touch()

    store = TraceStore(tmp_path)
    trace = TraceRecorder(store, enabled=True, display=display)
    shell = ShellRunner(tmp_path, timeout=8, trace=trace)
    command = python_command(
        "from pathlib import Path\n"
        "import sys, time\n"
        "print('READY-OUT')\n"
        "print('READY-ERR', file=sys.stderr)\n"
        "for _ in range(200):\n"
        "    if Path('seen').exists(): break\n"
        "    time.sleep(0.025)\n"
        "else: sys.exit(9)\n"
        "print('DONE')"
    )
    run_id = uuid4().hex
    with trace.turn(run_id, "user"), trace.tool(ToolCall("a", "bash", {"command": command})) as step:
        assert shell.run(command) == "Exit code: 0\nREADY-OUT\nDONE\nREADY-ERR"
        step.finish(step.process_status)
    events, _ = store.read(run_id)
    chunks = [(item["stream"], item["text"].strip()) for item in events if item["event"] == "tool_output"]
    assert ("stdout", "READY-OUT") in chunks and ("stderr", "READY-ERR") in chunks
    assert next(item for item in events if item["event"] == "tool_end")["exit_code"] == 0


def test_history_reads_redacted_steps_and_usage_after_exit(tmp_path, capsys, monkeypatch):
    marker = "test-value-without-common-provider-prefix"
    monkeypatch.setenv("DEMO_SECRET", marker)
    (tmp_path / "input.txt").write_text("Error: private file body", encoding="utf-8")
    failing = ("Write-Output 'test output'; exit 3" if os.name == "nt"
               else "printf 'test output\\n'; exit 3")
    harmless = "Write-Output 'should not run'" if os.name == "nt" else "printf 'should not run'"
    command = ("Write-Output 'PASSWORD = synthetic-value'" if os.name == "nt"
               else "printf 'PASSWORD = synthetic-value\\n'")
    # The command text does not contain the credential. The output does, from a file.
    escaped_marker = marker[:8] + "\x1b[31m" + marker[8:]
    (tmp_path / "fixture.txt").write_text(
        f"allowed\n{marker}\n{escaped_marker}\npostgresql://localuser:fixturepass@localhost/db\n",
        encoding="utf-8",
    )
    reading = "Get-Content fixture.txt" if os.name == "nt" else "cat fixture.txt"
    steps = [("a", "read_file", {"path": "input.txt"}), ("b", "bash", {"command": failing}),
             ("c", "bash", {"command": harmless}), ("d", "bash", {"command": command}),
             ("e", "bash", {"command": reading})]
    call = response(tools=steps)
    call.content.insert(0, type(call.content[0])(type="text", text="开始离线验证"))
    client = FakeClient([call, response("完成")])
    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    home = AgentHome(tmp_path / "trace-home")
    storage = WorkspaceStorage(home, tmp_path)
    with AgentSession(settings, client=client, trace_enabled=True,
                      trace_display=True, trace_actions=True, storage=storage) as session:
        answers = iter(("y", "n", "y"))
        session.components.console.reader = lambda _: next(answers)
        result = session.submit("private user prompt")
        assert result.display_text == "完成"
        run_id = session.components.trace.latest_id
        assert "模型 2 次" in session.submit("/trace").text
        assert "test output" in session.submit("/trace 02").text
        assert "退出码 3" in session.submit("/trace --failed").text
        assert "read_file" not in session.submit("/trace --failed").text
        assert "read_file | 完成" in session.submit("/trace").text
        assert "审批拒绝" in session.submit("/trace 03").text
        assert "审批拒绝" in session.submit("/trace 04").text
    assert len(client.calls) == 2
    captured = capsys.readouterr()
    assert "开始离线验证" in captured.err
    assert "等待响应" in captured.err
    for forbidden in (marker, "synthetic-value", "fixturepass", "should not run\n[03 · bash] 执行目录"):
        assert forbidden not in captured.out + captured.err
    journal = storage.read_dir("traces") / f"{run_id}.jsonl"
    saved = journal.read_text(encoding="utf-8")
    for text in ("private file body", "private user prompt", "开始离线验证", marker, "synthetic-value", "fixturepass"):
        assert text not in saved
    assert "test output" in saved and "已脱敏" in saved
    with journal.open("a", encoding="utf-8") as handle:
        handle.write("{cut off\n")
        handle.write(json.dumps({"schema_version": 1, "run_id": run_id, "time": "test-time",
                                 "event": "tool_start"}) + "\n")
    location = ["--workspace", str(tmp_path), "--agent-home", str(home.root)]
    assert main([*location, "--env-file", "absent", "--trace-history", run_id]) == 0
    output = capsys.readouterr().out
    assert "模型 2 次" in output and "跳过 2 条" in output
    assert main([*location, "--trace-history", "list"]) == 0
    assert run_id in capsys.readouterr().out
    separate = subprocess.run([sys.executable, "-X", "utf8", "-m", "python_agent",
                               *location, "--env-file", "absent",
                               "--trace-history", run_id, "--trace-failed"],
                              capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert separate.returncode == 0
    assert "退出码 3" in separate.stdout and "模型 2 次" in separate.stdout


def test_invalid_shell_arguments_skip_approval_and_keep_tool_results_paired(tmp_path):
    unused_command = python_command("print('invalid-command-marker')")
    valid_command = python_command("print('approved-output')")
    client = FakeClient([
        response(tools=[("bad", "bash", {"command": unused_command, "workdir": "src"}),
                        ("good", "bash", {"command": valid_command})]),
        response("done"),
    ])
    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    storage = WorkspaceStorage(AgentHome(tmp_path / "trace-home"), tmp_path)
    approvals = []
    pre_hooks = []

    def approve(prompt):
        approvals.append(prompt)
        return "y"

    with AgentSession(settings, client=client, trace_enabled=True, storage=storage) as session:
        session.components.console.reader = approve
        session.components.hooks.register("PreToolUse", lambda call: pre_hooks.append(call.id))
        assert session.submit("check tool validation").status == "allow"
        results = [block for message in session.history if isinstance(message["content"], list)
                   for block in message["content"] if block.get("type") == "tool_result"]
        run_id = session.components.trace.latest_id

    assert len(approvals) == 1 and pre_hooks == ["good"]
    assert [block["tool_use_id"] for block in results] == ["bad", "good"]
    assert "allowed fields: command, run_in_background" in results[0]["content"]
    assert "approved-output" in results[1]["content"]
    journal = (storage.read_dir("traces") / f"{run_id}.jsonl").read_text(encoding="utf-8")
    assert "invalid-command-marker" not in journal
    events = [json.loads(line) for line in journal.splitlines()]
    first_step = [event for event in events if event.get("step") == 1]
    assert [event["event"] for event in first_step] == ["tool_start", "tool_end"]
    assert first_step[-1]["status"] == "error" and first_step[-1]["summary"] == "参数校验失败"
    assert any(event.get("step") == 2 and event.get("exit_code") == 0 for event in events)


@pytest.mark.parametrize(("seconds", "expected"), [
    (13.87, "14s"),
    (59.999, "1m 0s"),
    (63.23, "1m 3s"),
    (83, "1m 23s"),
    (3599.999, "1h 0m 0s"),
    (3723.45, "1h 2m 3s"),
    (90000, "25h 0m 0s"),
])
def test_round_elapsed_matches_realtime_and_history(tmp_path, monkeypatch, seconds, expected):
    ticks = iter((0, seconds))
    monkeypatch.setattr(trace_runtime, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    home = AgentHome(tmp_path / "trace-home")
    store = TraceStore(tmp_path, storage=WorkspaceStorage(home, tmp_path))
    displayed = []
    trace = TraceRecorder(store, enabled=True, display=displayed.append)
    run_id = uuid4().hex
    with trace.turn(run_id, "user") as run:
        run.finish("ok")

    assert f" · {expected} · /trace {run_id}" in displayed[-1]
    events, skipped = store.read(run_id)
    assert skipped == 0 and events[-1]["elapsed"] == seconds
    usage = SimpleNamespace(report_for_turn=lambda _: "该轮没有用量。")
    history = TraceHistory(store, usage)
    assert history.query([run_id]).splitlines()[0] == f"执行记录 {run_id} | 完成 · {expected}"


def test_trace_history_displays_beijing_time_for_existing_utc_records(tmp_path, capsys):
    run_id = uuid4().hex
    home = AgentHome(tmp_path / "trace-home")
    storage = WorkspaceStorage(home, tmp_path)
    store = TraceStore(tmp_path, storage=storage)
    store.append(run_id, [
        {"event": "run_start", "source": "user", "time": "2026-12-03T17:58:39+00:00"},
        {"event": "tool_start", "step": 1, "tool": "read_file", "target": "demo.txt",
         "time": "2026-12-03T17:58:40.510058+00:00"},
    ])
    journal = store.root / f"{run_id}.jsonl"
    original = journal.read_bytes()

    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    with AgentSession(settings, client=FakeClient([]), storage=storage) as session:
        listing = session.submit("/trace list").text
        assert f"{run_id} | 2026-12-04 01:58:39+08:00（北京时间）" in listing
        detail = session.submit(f"/trace {run_id} 01").text
        assert "开始时间 2026-12-04 01:58:40.510058+08:00（北京时间）" in detail

    assert main(["--workspace", str(tmp_path), "--agent-home", str(home.root),
                 "--trace-history", run_id, "01"]) == 0
    assert capsys.readouterr().out.strip() == detail
    assert journal.read_bytes() == original


def test_background_timeout_is_saved_under_original_turn(tmp_path):
    command = "Start-Sleep -Milliseconds 5000" if os.name == "nt" else "sleep 5"
    client = FakeClient([response(tools=[("bg", "bash", {"command": command, "run_in_background": True})]),
                         response("后台已派发"), response("收到结果")])
    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    with AgentSession(settings, client=client, trace_enabled=True) as session:
        session.components.console.reader = lambda _: "y"
        session.components.shell.timeout = 0.4
        session.submit("执行后台任务")
        first_run = session.components.trace.latest_id
        for thread in session.components.background._threads:
            thread.join(timeout=5)
            assert not thread.is_alive()
        assert session.poll_events().text == "收到结果"
        assert session.components.trace.latest_id != first_run
        detail = session.submit(f"/trace {first_run} 01").text
        assert "bg_0001" in detail and "超时" in detail
        received = session.submit("/trace").text
        assert "通知 bg_0001" in received and "没有工具步骤。" in received
        events, _ = session.components.trace.store.read(session.components.trace.latest_id)
        incoming = next(e for e in events if e["event"] == "request_start")["input"]["notifications"]
        assert len(incoming) == 1
        assert incoming[0]["task_id"] == "bg_0001" and incoming[0]["call_id"] == "bg"
        assert incoming[0]["source_run"] == first_run


def test_trace_can_be_disabled_without_artifacts(tmp_path):
    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    with AgentSession(settings, client=FakeClient([response("完成")])) as session:
        assert session.submit("hello").text == "完成"
        assert "没有执行记录" in session.submit("/trace").text
    assert not (tmp_path / ".traces").exists()


def test_trace_unavailable_data_error_identifies_the_current_workspace(tmp_path, monkeypatch):
    home = AgentHome(tmp_path / "trace-home")
    store = TraceStore(tmp_path, storage=WorkspaceStorage(home, tmp_path))

    def inaccessible(*args):
        raise OSError("working directory is unavailable")

    monkeypatch.setattr(store, "recent", inaccessible)
    with pytest.raises(ValueError, match="当前工作区执行记录"):
        TraceHistory(store, None).query(["list"])


def test_slow_trace_display_does_not_delay_command_result(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def display(text):
        if text.endswith("block display here"):
            entered.set()
            release.wait(timeout=8)

    store = TraceStore(tmp_path)
    trace = TraceRecorder(store, enabled=True, display=display)
    shell = ShellRunner(tmp_path, timeout=2, trace=trace)
    command = python_command("print('block display here'); print(' ' * 55000 + 'last content')")
    run_id = uuid4().hex
    try:
        with trace.turn(run_id, "user"), trace.tool(ToolCall("a", "bash", {"command": command})) as step:
            output, code = shell.run_process(command, step=step)
            step.finish(step.process_status)
            assert code == 0 and entered.is_set() and not release.is_set()
            assert output == "block display here\n" + " " * 55000 + "last content"
    finally:
        release.set()
    assert any(event["event"] == "output_truncated" for event in store.read(run_id)[0])


def test_traced_command_keeps_content_after_large_leading_whitespace(tmp_path):
    trace = TraceRecorder(TraceStore(tmp_path), enabled=True)
    shell = ShellRunner(tmp_path, trace=trace)
    command = python_command("print(' ' * 55000 + 'meaningful output')")
    with trace.turn(uuid4().hex, "user"), trace.tool(ToolCall("a", "bash", {"command": command})) as step:
        assert shell.run(command) == "Exit code: 0\nmeaningful output"
        step.finish(step.process_status)


def test_untraced_shell_and_background_notification_keep_long_stderr_tail(tmp_path):
    from python_agent.mechanisms.background import BackgroundManager
    from python_agent.mechanisms.hooks import HookRegistry

    shell = ShellRunner(tmp_path)
    manager = BackgroundManager(shell, HookRegistry(), lambda: tmp_path)
    finished = threading.Event()
    manager.hooks.register("PostToolUse", lambda *_: finished.set())
    command = python_command("import sys; print('x'*55001); print('stderr tail', file=sys.stderr)")
    try:
        ident = manager.start(ToolCall("bg", "bash", {"command": command}))
        assert finished.wait(10)
    finally:
        manager.close()
    note, = manager.collect_results()
    assert ident in note and "x" * 55001 + "\nstderr tail</summary>" in note


def test_closing_a_running_command_preserves_cancelled_step(tmp_path):
    started = threading.Event()

    def display(text):
        if text.endswith("started child"):
            started.set()

    store = TraceStore(tmp_path)
    trace = TraceRecorder(store, enabled=True, display=display)
    shell = ShellRunner(tmp_path, timeout=10, trace=trace)
    command = python_command("import time; print('started child'); time.sleep(8)")
    run_id = uuid4().hex
    with trace.turn(run_id, "user"), trace.tool(ToolCall("a", "bash", {"command": command})) as step:
        result = []
        worker = threading.Thread(target=lambda: result.append(shell.run_process(command, step=step)))
        worker.start()
        try:
            assert started.wait(timeout=5)
        finally:
            shell.close()
            worker.join(timeout=5)
        assert not worker.is_alive()
        assert len(result) == 1 and tuple(result[0]) == ("Error: command cancelled", None)
        assert result[0].cancel_reason == "host_close"
        step.finish(step.process_status)
    assert store.read(run_id)[0][-1]["status"] == "cancelled"


def test_journal_append_serializes_across_processes(tmp_path):
    run_id = uuid4().hex
    code = ("from pathlib import Path; import sys; "
            "from python_agent.mechanisms.trace.store import TraceStore; "
            "TraceStore(Path(sys.argv[1])).append(sys.argv[2], "
            "[{'event': 'fixture', 'index': i, 'writer': sys.argv[3]} for i in range(80)])")
    children = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), run_id, str(i)])
                for i in range(3)]
    assert all(child.wait(timeout=10) == 0 for child in children)
    events, skipped = TraceStore(tmp_path).read(run_id)
    assert skipped == 0 and len(events) == 240
    assert {(item["writer"], item["index"]) for item in events} == {
        (str(i), n) for i in range(3) for n in range(80)
    }
