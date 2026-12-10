from types import SimpleNamespace as NS
from decimal import Decimal
import json
import pytest

from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore
from python_agent.mechanisms.web.providers.mimo import MimoSearchProvider
from python_agent.mechanisms.web.service import WebService


def search_reply(**overrides):
    return NS(**{**dict(model="mimo-v2.6-flash", choices=[NS(finish_reason="stop", message=NS(
        content="搜索总结", error_message=None, annotations=[NS(type="url_citation", title="官方文档",
        url="https://example.com/docs", summary="来源摘要", publish_time="2026-11-03")]))],
        usage=NS(prompt_tokens=10000, completion_tokens=2000,
                 prompt_tokens_details=NS(cached_tokens=8000),
                 web_search_usage=NS(tool_usage=2, page_usage=3))), **overrides})


def test_mimo_search_independent_request_and_plugin_cost(tmp_path):
    calls = []
    client = NS(chat=NS(completions=NS(create=lambda **kwargs: calls.append(kwargs) or search_reply())))
    recorder = UsageRecorder(UsageStore(tmp_path), "https://other.example/v1")
    provider = MimoSearchProvider(lambda: client, recorder)
    with recorder.turn():
        result = provider.search("Python 官方文档", 3)
    assert result.sources[0].url == "https://example.com/docs"
    assert result.summary == "搜索总结"
    assert calls[0]["messages"][-1]["content"] == "Python 官方文档"
    assert len(calls[0]["messages"]) == 2
    assert calls[0]["tools"][0]["type"] == "web_search"
    assert calls[0]["tools"][0]["max_keyword"] == 1
    row = recorder.store.read()[0]
    assert row["purpose"] == "web_search"
    assert row["plugin_usage"] == {"tool_usage": 2, "page_usage": 3}
    assert Decimal(row["model_estimated_cost"]) == Decimal("0.00616")
    assert Decimal(row["plugin_estimated_cost"]) == Decimal("0.032")
    assert Decimal(row["estimated_cost"]) == Decimal("0.03816")
    assert "插件" in UsageService(recorder.store, recorder).report()


def test_missing_plugin_usage_keeps_model_cost_but_total_unknown(tmp_path):
    raw = search_reply(usage=NS(prompt_tokens=10000, completion_tokens=2000,
                              prompt_tokens_details=NS(cached_tokens=8000)))
    recorder = UsageRecorder(UsageStore(tmp_path), "https://api.xiaomimimo.com/anthropic")
    recorder.request(lambda: raw, "openai", "mimo-v2.6-flash", plugin_expected=True)
    row = recorder.store.read()[0]
    assert row["estimated_cost"] is None and row["model_estimated_cost"] == "0.00616"
    assert row["plugin_estimated_cost"] is None
    report = UsageService(recorder.store, recorder).report()
    assert "¥0.00616000" in report and "插件费用未知 1" in report


def test_failed_search_is_logged_without_leaking_exception(tmp_path):
    def fail(**kwargs):
        raise RuntimeError("secret-credential")
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = MimoSearchProvider(lambda: NS(chat=NS(completions=NS(create=fail))), recorder)
    result = WebService(provider).search("query")
    assert result["status"] == "error"
    row = recorder.store.read()[0]
    assert row["status"] == "error" and row["plugin_estimated_cost"] is None
    assert "secret-credential" not in json.dumps(result) + recorder.store.path.read_text(encoding="utf-8")


def test_plugin_error_return_does_not_hide_consumed_usage(tmp_path):
    raw = search_reply(choices=[NS(finish_reason="stop", message=NS(error_message="plugin disabled"))])
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = MimoSearchProvider(lambda: NS(chat=NS(completions=NS(create=lambda **_: raw))), recorder)
    assert WebService(provider).search("query")["status"] == "error"
    assert recorder.store.read()[0]["estimated_cost"] == "0.03816"


@pytest.mark.parametrize("query,limit", [("", 5), ("x" * 2001, 5), ("q", 0), ("q", True), ("q", 11)])
def test_invalid_parameters_do_not_call_provider(query, limit):
    provider = NS(search=lambda *_: pytest.fail("must not request"))
    assert WebService(provider).search(query, limit)["status"] == "error"


def test_source_limit_does_not_change_reported_plugin_usage(tmp_path):
    raw = search_reply()
    raw.choices[0].message.annotations.append(NS(title="第二条", url="https://example.org/", summary="second"))
    raw.choices[0].message.annotations.append(NS(title="非法", url="javascript:alert(1)", summary="bad"))
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = MimoSearchProvider(lambda: NS(chat=NS(completions=NS(create=lambda **_: raw))), recorder)
    result = provider.search("q", 1)
    assert len(result.sources) == 1 and result.truncated
    assert recorder.store.read()[0]["plugin_usage"]["tool_usage"] == 2


def test_old_ledger_records_remain_compatible(tmp_path):
    store = UsageStore(tmp_path)
    store.append({"schema_version": 1, "session_id": "old", "turn_id": "old", "started_at": "2026-11-02T00:00:00+00:00",
        "purpose": "main", "model": "m", "protocol": "anthropic", "request_id": "old", "status": "completed",
        "usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 2, "reasoning_tokens": None}, "estimated_cost": "0.000014"})
    recorder = UsageRecorder(store, "https://api.xiaomimimo.com/v1")
    recorder.request(search_reply, "openai", "mimo-v2.6-flash", plugin_expected=True)
    report = UsageService(store).report("all", True)
    assert "请求 2 次" in report and "¥0.03817400" in report


def test_known_plugin_cost_does_not_depend_on_model_token_price(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path), "https://api.xiaomimimo.com/v1")
    recorder.request(lambda: search_reply(model="mimo-version-not-in-token-price-table"),
                     "openai", "mimo-v2.6-flash", plugin_expected=True)
    row = recorder.store.read()[0]
    assert row["model_estimated_cost"] is None and row["estimated_cost"] is None
    assert row["plugin_estimated_cost"] == "0.032"
    assert "¥0.03200000" in UsageService(recorder.store, recorder).report()
