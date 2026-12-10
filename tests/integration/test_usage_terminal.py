import json
from types import SimpleNamespace as NS
import warnings

import httpx2 as httpx
from anthropic import Anthropic
from openai import OpenAI
import pytest

from python_agent.cli import main
from python_agent.config import Settings
from python_agent.llm.openai import OpenAIModel
from python_agent.mechanisms.usage import UsageRecorder, UsageStore
from python_agent.session import AgentSession

MODEL = "mimo-v2.6-flash"
URL = "https://api.xiaomimimo.com/anthropic"


def test_offline_usage_never_creates_client_or_loads_env(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("must not load live configuration")
    monkeypatch.setattr(Settings, "load", forbidden)
    assert main(["--workspace", str(tmp_path), "--usage", "all", "--details"]) == 0
    assert "请求 0 次" in capsys.readouterr().out


def test_real_anthropic_sdk_with_mock_transport_and_auxiliary_calls(tmp_path, capsys):
    requests = []
    def handle(request):
        requests.append(json.loads(request.content))
        assert request.url.path == "/anthropic/v1/messages"
        return httpx.Response(200, json={"id": "msg_test", "type": "message", "role": "assistant",
            "model": MODEL, "content": [{"type": "text", "text": "done"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 2000, "cache_read_input_tokens": 8000, "output_tokens": 2000}})
    client = Anthropic(api_key="offline-dummy", base_url=URL, max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(handle)))
    settings = Settings(tmp_path, model=MODEL, base_url=URL, enable_memory=False)
    try:
        with AgentSession(settings, client=client, trace_enabled=True, trace_display=True) as session:
            assert session.submit("hello").text == "done"
            output = capsys.readouterr()
            assert output.out.splitlines() == [
                "用量 · 最近一轮 | 请求 1 次 | 失败 0 次",
                "输入 token 10,000 | 输出 token 2,000 | 预估费用 ¥0.00616000 CNY",
            ]
            assert "等待响应" in output.err and "[追踪" in output.err
            last_turn = session.components.usage.recorder.last_turn_id
            usage_report = session.submit("/usage turn --details").text
            assert "请求 1 次" in usage_report and "缓存命中 8,000" in usage_report
            assert "已知部分预估费用：¥0.00616000 CNY" in usage_report
            assert "费用按请求时公开单价估算" in usage_report and "未报告明细" in usage_report
            assert "请求 ID" in usage_report
            trace_report = session.submit("/trace").text
            assert "本次执行" in trace_report and "缓存命中 8,000" in trace_report
            session.submit("/help")
            assert session.components.usage.recorder.last_turn_id == last_turn
            session.submit("/compact")
            assert session.components.usage.records("turn")[0]["purpose"] == "context_summary"
            # 所有辅助模型从 bootstrap 取得独立用途，但共用同一个记录边界。
            components = session.components
            for scoped in (components.memory_retriever.model, components.memory_consolidator.model,
                           components.goal.evaluator.model, components.teams.model,
                           components.workflow.runner_factory().model):
                scoped.complete([{"role": "user", "content": "offline auxiliary"}])
            records = components.usage.records("session")
            assert {r["purpose"] for r in records} >= {
                "main", "context_summary", "memory_retrieval", "memory_consolidation", "goal_evaluation", "team", "workflow"}
            assert len(records) == len(requests) == 7
    finally:
        client.close()


def test_real_responses_sdk_mock_wire(tmp_path):
    requests = []
    def handle(request):
        requests.append(json.loads(request.content))
        assert request.url.path == "/v1/responses"
        return httpx.Response(200, json={"id": "resp_test", "object": "response", "created_at": 1,
            "status": "completed", "model": MODEL,
            "output": [{"type": "message", "id": "msg_test", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "done", "annotations": []}]}],
            "usage": {"input_tokens": 10000, "input_tokens_details": {"cached_tokens": 8000},
                      "output_tokens": 2000, "output_tokens_details": {"reasoning_tokens": 500}, "total_tokens": 12000}})
    client = OpenAI(api_key="offline-dummy", base_url="https://api.xiaomimimo.com/v1", max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(handle)))
    try:
        with AgentSession(Settings(tmp_path, protocol="openai_responses", model=MODEL,
                                   base_url="https://api.xiaomimimo.com/v1", enable_memory=False), client=client) as session:
            assert session.submit("hello").text == "done"
            record = session.components.usage.records()[0]
            assert record["estimated_cost"] == "0.00616"
            assert record["usage"]["reasoning_tokens"] == 500
            assert requests[0]["store"] is False
    finally:
        client.close()


def test_parameter_retry_records_both_real_attempts(tmp_path):
    n = 0
    def create(**kwargs):
        nonlocal n
        n += 1
        if n == 1:
            raise ValueError("use max_completion_tokens")
        return NS(choices=[NS(finish_reason="stop", message=NS(content="ok"))],
                  usage=NS(prompt_tokens=5, completion_tokens=2, prompt_tokens_details=NS(cached_tokens=0)))
    recorder = UsageRecorder(UsageStore(tmp_path), URL)
    model = OpenAIModel(NS(chat=NS(completions=NS(create=create))), MODEL, recorder=recorder)
    assert model.complete([]).text == "ok"
    rows = recorder.store.read()
    assert len(rows) == 2 and rows[0]["status"] == "error"
    assert rows[0]["estimated_cost"] is None and rows[1]["estimated_cost"] is not None


def test_accounting_failure_with_warning_errors_preserves_result(tmp_path, monkeypatch):
    recorder = UsageRecorder(UsageStore(tmp_path))
    monkeypatch.setattr(recorder.store, "append", lambda _: (_ for _ in ()).throw(OSError()))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert recorder.request(lambda: "result", "anthropic", MODEL) == "result"
