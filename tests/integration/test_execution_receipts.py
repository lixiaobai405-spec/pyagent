import json
import os
import sys
from threading import Event

import pytest

from python_agent.config import ConfigError, Settings
from python_agent.core.models import ToolCall
from python_agent.infrastructure.agent_home import WorkspaceStorage, resolve_agent_home
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.verification import Check, ProjectVerification
from python_agent.mechanisms.background import BackgroundManager
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.trace.runtime import TraceRecorder
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.session import AgentSession
from python_agent.tools.shell import ShellRunner

from conftest import FakeClient, response


def test_single_process_preserves_literal_arguments_and_exit(tmp_path):
    runner = ShellRunner(tmp_path)
    result = runner.run(sys.executable, arguments=["-c", "import sys; print(sys.argv[1]); sys.exit(7)", "a & b"])
    assert result.startswith("Error: command exited with status 7\na & b")
    assert json.loads(result.split("Shell receipt: ")[1])["exit_code"] == 7


@pytest.mark.parametrize(("case", "status", "details"), [
    ("nonzero", "failed", {"exit_code": 7}),
    ("missing", "start_failed", {"exit_code": None, "error_type": "FileNotFoundError"}),
    ("timeout", "timeout", {"exit_code": None, "timeout_seconds": 0.4}),
])
def test_process_status_matches_receipt_wait_notification_and_trace(tmp_path, case, status, details):
    program = str(tmp_path / "absent.exe") if case == "missing" else sys.executable
    source = "import time; time.sleep(20)" if case == "timeout" else "raise SystemExit(7)"
    data = {"command": program, "arguments": ["-c", source]}
    trace = TraceRecorder(TraceStore(tmp_path), enabled=True)
    shell = ShellRunner(tmp_path, timeout=0.4, trace=trace)
    manager = BackgroundManager(shell, HookRegistry(), lambda: tmp_path)
    run_id = "f" * 32
    try:
        with trace.turn(run_id, "user"), trace.tool(ToolCall("fg", "bash", data)) as step:
            result = shell.run(program, arguments=data["arguments"])
            receipt = json.loads(result.split("Shell receipt: ")[1])
            expected = {"status": status, **details}
            assert all(receipt[key] == value for key, value in expected.items())
            step.finish(step.process_status)
        with trace.turn(run_id, "user"), trace.tool(ToolCall("bg", "bash", data)) as step:
            task_id = manager.start(ToolCall("bg", "bash", data), step=step)
            state = manager.wait(task_id, timeout_seconds=5)
        assert all(state[key] == value for key, value in expected.items())
        note, = manager.collect_results()
        assert f"<status>{status}</status>" in note
        assert manager.wait(task_id, 1) == state | {"notification": "delivered"}
        events, _ = trace.store.read(run_id)
        assert [item["process"] for item in events if item["event"] == "tool_end"] == [expected, expected]
    finally:
        manager.close()


def test_untraced_background_close_reports_cancelled(tmp_path):
    shell = ShellRunner(tmp_path)
    manager = BackgroundManager(shell, HookRegistry(), lambda: tmp_path)
    event = Event()
    real_run = shell.run_process

    def run(*args, **kwargs):
        event.set()
        return real_run(*args, **kwargs)

    shell.run_process = run
    task = manager.start(ToolCall("bg", "bash", {
        "command": sys.executable, "arguments": ["-c", "import time; time.sleep(30)"],
    }))
    try:
        assert event.wait(3)
    finally:
        manager.close()
    result = manager.wait(task, 3)
    assert result["status"] == "cancelled" and result["cancel_reason"] == "host_close"
    assert result["exit_code"] is None


@pytest.mark.skipif(os.name != "nt", reason="Windows batch exit semantics")
def test_windows_batch_returns_native_exit(tmp_path):
    batch = tmp_path / "probe script.cmd"
    batch.write_text("@echo off\necho %~1\nexit /b 23\n", encoding="ascii")
    output, code = ShellRunner(tmp_path).run_process(batch.name, arguments=["-Dtest=A,B"])
    assert code == 23
    assert output.strip() == "-Dtest=A,B"


def write_checks(root, script, inputs=()):
    path = root / ".pyagent"
    path.mkdir()
    (path / "verification.toml").write_text(
        f"""[checks.i18n]
command = {json.dumps(sys.executable)}
arguments = ["-c", {json.dumps(script)}]
reports = ["i18n.xml"]
inputs = {json.dumps(list(inputs))}
""",
        encoding="utf-8",
    )


def test_successful_unrelated_command_cannot_erase_failed_verification(make_session, tmp_path):
    write_checks(tmp_path, "raise SystemExit(3)")
    session = make_session([
        response(tools=[("a", "verify_project", {"name": "i18n"})]),
        response(tools=[("b", "bash", {"command": sys.executable, "arguments": ["-c", "print('green')"]})]),
        response("完成"),
        response("仍缺少检查"),
    ])
    session.components.permissions.set_mode("no-prompt")
    result = session.submit("检查项目")
    assert result.status == "verification_incomplete"
    assert result.final_text is None
    assert "i18n (failed)" in result.reason
    calls = session.components.client.calls
    assert "i18n" in calls[-1]["system"]
    assert "Verification receipt" in str(calls[-1]["messages"])
    assert "green" in str(calls[-1]["messages"])


def test_named_run_completes_with_fresh_surefire_report(make_session, tmp_path):
    xml = '<testsuite tests="2" failures="0" errors="0" skipped="0"/>'
    write_checks(tmp_path, f"from pathlib import Path; Path('i18n.xml').write_text({xml!r})")
    session = make_session([response(tools=[("a", "verify_project", {"name": "i18n"})]), response("两项通过")])
    session.components.permissions.set_mode("no-prompt")
    assert session.submit("跑验证").status == "allow"
    receipt = session.components.loop.verification.status()["i18n"]
    assert receipt["status"] == "passed"
    assert receipt["exit_code"] == 0
    assert receipt["counts"]["tests"] == 2


def test_explicit_verification_blocks_omitted_checks_but_ordinary_chat_remains_light(make_session, tmp_path):
    write_checks(tmp_path, "pass")
    session = make_session([response("ordinary answer"), response("done"), response("still done")])
    assert session.submit("普通问答").status == "allow"
    result = session.submit("开发并验收", require_verification=True)
    assert result.status == "verification_incomplete"
    assert result.display_text == ""
    assert result.final_text is None and "i18n (not_run)" in result.reason
    assert '"i18n": "not_run"' in session.components.client.calls[1]["system"]
    assert session.components.client.calls[0]["system"].find("Required project checks") == -1


def test_strict_verification_without_project_config_does_not_call_model(make_session):
    session = make_session([])
    result = session.submit("开发并验收", require_verification=True)
    assert result.status == "verification_incomplete"
    assert session.history == []
    assert session.components.client.calls == []


def test_repeated_failure_advice_and_explicit_retry(make_session):
    args = {"command": sys.executable, "arguments": ["-c", "raise SystemExit(17)"]}
    session = make_session([
        response(tools=[("one", "bash", args)]),
        response(tools=[("two", "bash", args)]),
        response(tools=[("three", "bash", args)]),
        response(tools=[("explicit", "bash", args | {"retry_failed": True})]),
        response("done"),
    ])
    session.components.permissions.set_mode("no-prompt")
    assert session.submit("Run twice and inspect").status == "allow"
    requests = session.components.client.calls
    assert ["Repeated command returned" in req["system"] for req in requests] == [False, False, True, False, False]
    output = [b["content"] for m in requests[-1]["messages"] if isinstance(m["content"], list)
              for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    assert len(output) == 4 and sum(x.startswith("Error: command exited") for x in output) == 3
    assert output[2].startswith("Repeated command skipped")


def test_relevant_edit_after_green_requires_a_fresh_check(make_session, tmp_path):
    xml = '<testsuite tests="1" failures="0" errors="0" skipped="0"/>'
    (tmp_path / "source.txt").write_text("first", encoding="utf-8")
    write_checks(tmp_path, f"from pathlib import Path; Path('i18n.xml').write_text({xml!r})", ("source.txt",))
    session = make_session([
        response(tools=[("a", "verify_project", {"name": "i18n"})]),
        response(tools=[("b", "write_file", {"path": "source.txt", "content": "other"})]),
        response("claimed complete"),
        response(tools=[("c", "verify_project", {"name": "i18n"})]),
        response("checked again"),
    ])
    session.components.permissions.set_mode("no-prompt")
    result = session.submit("开发并验收", require_verification=True)
    assert result.status == "allow" and result.final_text == "checked again"
    assert result.display_text == "checked again"
    assert '"i18n": "stale"' in session.components.client.calls[-2]["system"]
    assert session.components.loop.verification.status()["i18n"]["status"] == "passed"


def test_input_snapshot_checks_added_removed_and_unrelated_files(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    file = source / "file"
    file.write_text("1")
    verification = ProjectVerification(Workspace(tmp_path), {"unit": Check("probe", (), (), inputs=("src",))})
    verification.select("unit")
    run = verification.start("unit", tmp_path)
    (tmp_path / "unrelated").write_text("new")
    assert run.finish(0)["status"] == "passed"
    assert verification.pending() == {}
    (source / "new").write_text("new")
    file.unlink()
    assert verification.pending() == {"unit": "stale"}
    assert verification.status()["unit"]["changed_inputs"] == ["src/file", "src/new"]
    run = verification.start("unit", tmp_path)
    (source / "new").write_text("now changed")
    assert run.finish(0)["status"] == "stale"


def test_load_invalid_project_verification_reports_config_path(tmp_path):
    write_checks(tmp_path, "pass")
    (tmp_path / ".pyagent/verification.toml").write_text("[checks.i18n", encoding="utf-8")
    with pytest.raises(ConfigError, match="verification.toml"):
        ProjectVerification.load(Workspace(tmp_path))


def test_requested_rerun_cannot_inherit_old_pass(tmp_path):
    verification = ProjectVerification(Workspace(tmp_path), {"unit": Check("probe", (), ())})
    verification.select("unit")
    verification.start("unit", tmp_path).finish(0)
    verification.select("unit")
    assert verification.pending() == {"unit": "not_run"}


@pytest.mark.parametrize(("tests", "skipped", "fresh", "status"), [
    (2, 0, False, "incomplete"),
    (2, 2, True, "skipped"),
    (2, 1, True, "passed"),
])
def test_receipt_requires_fresh_evidence_and_at_least_one_pass(tmp_path, tests, skipped, fresh, status):
    report = tmp_path / "junit.xml"
    report.write_text("<testsuite tests='1' failures='0' errors='0' skipped='0'/>")
    previous = report.stat()
    verify = ProjectVerification(Workspace(tmp_path), {"unit": Check("probe", (), ("junit.xml",), allow_skipped=True)})
    verify.select("unit")
    handle = verify.start("unit", tmp_path)
    if fresh:
        report.write_text(f"<testsuite tests='{tests}' failures='0' errors='0' skipped='{skipped}'/>")
        os.utime(report, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    assert handle.finish(0)["status"] == status


def test_skip_reason_comes_from_fresh_report(tmp_path):
    verification = ProjectVerification(Workspace(tmp_path), {"db": Check("probe", (), ("db.xml",))})
    run = verification.start("db", tmp_path)
    (tmp_path / "db.xml").write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="1">'
        '<testcase><skipped message="Docker is not available"/></testcase></testsuite>',
        encoding="utf-8",
    )
    result = run.finish(0)
    assert result["status"] == "skipped"
    assert result["skipped_reasons"] == {"db.xml": {"Docker is not available": 1}}


def test_archived_background_wait_returns_status_and_delivers_full_result_once(tmp_path):
    argv = ["-c", "print('BEGIN'); print('x' * 40000); print('END'); raise SystemExit(7)"]
    config = Settings(workspace=tmp_path, model="fake", enable_memory=False)
    client = FakeClient([
        response(tools=[("a", "bash", {"command": sys.executable, "arguments": argv,
                                      "run_in_background": True, "output_mode": "archive"})]),
        response(tools=[("b", "wait_background", {"task_id": "bg_0001", "timeout_seconds": 3})]),
        response("收到失败通知"),
    ])
    storage = WorkspaceStorage(resolve_agent_home(None), tmp_path)
    with AgentSession(config, client=client, storage=storage) as session:
        session.components.permissions.set_mode("no-prompt")
        assert session.submit("后台归档").status == "allow"
        final = client.calls[-1]["messages"]
        notes = [b["text"] for m in final for b in m["content"]
                 if isinstance(m["content"], list) and isinstance(b, dict) and b.get("type") == "text"
                 and b.get("text", "").startswith("<task_notification>")]
        assert len(notes) == 1
        note = notes[0]
        assert "<exit_code>7</exit_code>" in note and "x" * 100 not in note
        reference = note.split("Full output: ")[1].split()[0]
        full = session.components.context.read_artifact(reference)
        assert full == "Error: command exited with status 7\nBEGIN\n" + "x" * 40000 + "\nEND"
        receipt = json.loads(note.split("Shell receipt: ")[1].split("</summary>")[0])
        assert receipt["output_chars"] == len(full)
        assert session.poll_events() is None
        assert session.components.background.wait("bg_0001", 1)["notification"] == "delivered"
