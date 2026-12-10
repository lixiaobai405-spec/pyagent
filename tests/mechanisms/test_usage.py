from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import multiprocessing
from types import SimpleNamespace as NS

import pytest

from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore, ScopedModel
from python_agent.mechanisms.usage.models import TokenUsage
from python_agent.mechanisms.usage.normalization import normalize_usage
from python_agent.mechanisms.usage.pricing import price_for, estimate_cost

MIMO = "https://api.xiaomimimo.com/anthropic"
MODEL = "mimo-v2.6-flash"


def raw():
    return NS(model=MODEL, usage=NS(input_tokens=2000, cache_read_input_tokens=8000,
                                   output_tokens=2000))


def test_anthropic_normalization_and_precise_cost():
    usage = normalize_usage(raw(), "anthropic")
    assert usage.input_tokens == 10000 and usage.cached_input_tokens == 8000
    assert Decimal(estimate_cost(usage, price_for(MIMO, MODEL))) == Decimal("0.00616")


def test_anthropic_sdk_optional_null_and_thinking_details():
    usage = normalize_usage(NS(usage=NS(input_tokens=50, output_tokens=20,
        cache_read_input_tokens=None, cache_creation_input_tokens=None,
        output_tokens_details=NS(thinking_tokens=10))), "anthropic")
    assert usage.input_tokens == 50 and usage.cached_input_tokens == 0 and usage.reasoning_tokens == 10


def test_undocumented_cache_creation_price_is_unknown():
    assert estimate_cost(TokenUsage(100, 20, 30, 10), price_for(MIMO, MODEL)) is None


@pytest.mark.parametrize("protocol,input_name,output_name,details", [
    ("openai", "prompt_tokens", "completion_tokens", "prompt_tokens_details"),
    ("openai_responses", "input_tokens", "output_tokens", "input_tokens_details"),
])
def test_openai_normalization_does_not_double_count_cache_or_reasoning(protocol, input_name, output_name, details):
    output_details = "completion_tokens_details" if protocol == "openai" else "output_tokens_details"
    result = normalize_usage(NS(usage={input_name: 10000, output_name: 2000,
                                      details: {"cached_tokens": 8000}, output_details: {"reasoning_tokens": 500}}), protocol)
    assert result.input_tokens == 10000 and result.reasoning_tokens == 500
    assert Decimal(estimate_cost(result, price_for(MIMO, MODEL))) == Decimal("0.00616")


@pytest.mark.parametrize("url", ["https://other.example/v1", "https://api.xiaomimimo.com.evil/v1",
                                 "https://token-plan-cn.xiaomimimo.com/v1", "http://api.xiaomimimo.com/v1"])
def test_unknown_provider_and_subscription_have_no_price(url):
    assert price_for(url, MODEL) is None


def test_unknown_usage_and_model_are_not_zero_cost():
    assert estimate_cost(TokenUsage(), price_for(MIMO, MODEL)) is None
    assert estimate_cost(TokenUsage(100, None, 0, 20), price_for(MIMO, MODEL)) is None
    assert price_for(MIMO, "unknown") is None


def test_missing_usage_stays_unknown_and_error_does_not_leak(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path), MIMO)
    with recorder.turn(), recorder.scope(purpose="test"):
        with pytest.raises(RuntimeError):
            recorder.request(lambda: (_ for _ in ()).throw(RuntimeError("SECRET-KEY")), "anthropic", MODEL)
    record = recorder.store.read()[0]
    assert record["status"] == "error" and record["estimated_cost"] is None
    assert "SECRET-KEY" not in recorder.store.path.read_text(encoding="utf-8")
    service = UsageService(recorder.store, recorder)
    assert "费用未知 1 次" in service.report()
    assert service.report_turn_summary().splitlines()[1:] == [
        "输入 token 未知 | 输出 token 未知 | 预估费用 未知",
    ]
    with recorder.turn():
        recorder.request(raw, "anthropic", MODEL)
        recorder.request(lambda: NS(model=MODEL), "anthropic", MODEL)
    assert service.report_turn_summary().splitlines()[1:] == [
        "输入 token 10,000（部分已报告） | 输出 token 2,000（部分已报告） | 预估费用 ¥0.00616000 CNY（部分已知）",
    ]


def test_restart_reads_price_snapshot_not_current_prices(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path), MIMO)
    with recorder.turn():
        recorder.request(raw, "anthropic", MODEL)
    service = UsageService(UsageStore(tmp_path))
    assert "0.00616000" in service.report("all", details=True)
    assert service.records("all")[0]["price"]["version"]


def _append_process(root, n):
    store = UsageStore(root)
    for i in range(n):
        store.append({"i": i})


def test_cross_process_append_is_complete(tmp_path):
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_append_process, args=(tmp_path, 20)) for _ in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(20)
        assert worker.exitcode == 0
    assert len(UsageStore(tmp_path).read()) == 60


def test_concurrent_scopes_are_isolated(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path), MIMO)
    def run(n):
        with recorder.scope(purpose=f"worker-{n}", turn_id=str(n)):
            recorder.request(raw, "anthropic", MODEL)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run, range(8)))
    records = recorder.store.read()
    assert len(records) == 8
    assert all(r["purpose"] == f"worker-{r['turn_id']}" for r in records)


def test_disk_failure_does_not_retry_model(tmp_path, monkeypatch):
    recorder = UsageRecorder(UsageStore(tmp_path), MIMO)
    def fail(_):
        raise OSError("disk full")
    monkeypatch.setattr(recorder.store, "append", fail)
    calls = []
    with pytest.warns(RuntimeWarning, match="写入失败"):
        result = recorder.request(lambda: calls.append(1) or raw(), "anthropic", MODEL)
    assert result.model == MODEL and calls == [1] and recorder.write_failures == 1
