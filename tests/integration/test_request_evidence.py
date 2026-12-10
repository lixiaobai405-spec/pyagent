from hashlib import sha256
import json
import sys
from types import SimpleNamespace as NS

import pytest

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import provider_for
from python_agent.mechanisms.background import BackgroundNotice
from python_agent.mechanisms.trace.runtime import TraceRecorder
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.mechanisms.usage.recorder import UsageRecorder
from python_agent.mechanisms.usage.store import UsageStore
from python_agent.session import AgentSession


@pytest.mark.parametrize("protocol", ["anthropic", "openai", "openai_responses"])
def test_trace_reads_wire_inputs_for_all_provider_adapters(tmp_path, protocol):
    secret = "synthetic-only-password"
    result = "完整工具正文🐕"
    note = "<task_notification>\n  <task_id>bg_0001</task_id>\n</task_notification>"
    trace = TraceRecorder(TraceStore(tmp_path), enabled=True, secrets=[secret])
    trace.notification(BackgroundNotice(note, NS(id="bg_0001", call=NS(id="a"), source_run="b" * 32)))
    recorder = UsageRecorder(UsageStore(tmp_path))
    recorder.trace = trace
    captured = []

    def send(**payload):
        captured.append(payload)
        if protocol == "anthropic":
            return NS(content=[NS(type="text", text="done")], stop_reason="end_turn")
        if protocol == "openai":
            return NS(choices=[NS(message=NS(content="done"), finish_reason="stop")])
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "done"}]}]}

    client = NS(messages=NS(create=send), chat=NS(completions=NS(create=send)), responses=NS(create=send))
    settings = Settings(tmp_path, protocol=protocol, model="offline")
    model = provider_for(settings).create_model(client, settings)
    model.recorder = recorder
    with recorder.scope(purpose="main"), trace.turn("a" * 32, "user"):
        model.complete([
            {"role": "user", "content": secret},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "a", "name": "bash", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": result}]},
            {"role": "user", "content": [{"type": "text", "text": note}]},
            {"role": "user", "content": note.replace("bg_0001", "bg_9999")},
        ])
    events, _ = trace.store.read("a" * 32)
    entry = next(item for item in events if item["event"] == "request_start")
    evidence = entry["input"]
    actual = captured[0]["input" if protocol == "openai_responses" else "messages"]
    assert entry["protocol"] == protocol and evidence["items"] == len(actual)
    tool, = evidence["tool_results"]
    assert tool["chars"] == len(result) and tool["sha256"] == sha256(result.encode()).hexdigest()
    assert [event["task_id"] for event in evidence["notifications"]] == ["bg_0001"]
    assert "payload_file" not in entry and secret not in json.dumps(events)
    assert not list(trace.store.root.glob("*.requests"))


def test_named_tool_joins_request_task_artifact_and_diagnostic_payload(tmp_path):
    (tmp_path / ".pyagent").mkdir()
    (tmp_path / ".pyagent/verification.toml").write_text(
        f'[checks.probe]\ncommand={json.dumps(sys.executable)}\narguments=["-c","print(42)"]\n', encoding="utf-8")
    client = FakeClient([
        response(tools=[("a", "verify_project", {"name": "probe", "run_in_background": True, "output_mode": "archive"})]),
        response(tools=[("wait", "wait_background", {"task_id": "bg_0001", "timeout_seconds": 5})]),
        response("done"),
    ])
    storage = WorkspaceStorage(AgentHome(tmp_path / "home"), tmp_path)
    secret = "synthetic-diagnostic-secret"
    settings = Settings(tmp_path, model="offline", api_key=secret, enable_memory=False, trace_payloads=True)
    with AgentSession(settings, client=client, trace_enabled=True, storage=storage) as session:
        session.components.permissions.set_mode("no-prompt")
        assert session.submit(f"verify probe {secret}", require_verification=True).status == "allow"
        trace = session.components.trace
        events, _ = trace.store.read(trace.latest_id)
    requested = [event for event in events if event["event"] == "request_start"]
    step = next(event for event in events if event["event"] == "tool_start" and event["call_id"] == "a")
    assert (step["model_tool"], step["tool"], step["request"]) == ("verify_project", "bash", 1)
    end = next(event for event in events if event["event"] == "tool_end" and event["step"] == step["step"])
    assert end["result_chars"] > 0 and end["artifact"].startswith("tool-result:")
    assert requested[-1]["input"]["notifications"][0]["task_id"] == "bg_0001"
    assert requested[-1]["input"]["notifications"][0]["call_id"] == "a"
    assert requested[-1]["input"]["notifications"][0]["source_run"] == trace.latest_id
    first = (trace.store.root / requested[0]["payload_file"]).read_text(encoding="utf-8")
    assert "verify probe" in first and secret not in first and secret not in json.dumps(events)
    assert len(list(trace.store.root.glob("*.requests/*.json"))) == 3


def test_diagnostic_flag_without_tracing_creates_no_trace_payloads(tmp_path):
    settings = Settings(tmp_path, model="offline", trace_payloads=True, enable_memory=False)
    with AgentSession(settings, client=FakeClient([response("done")])) as session:
        assert session.submit("no traces").status == "allow"
    assert not (tmp_path / ".traces").exists()
