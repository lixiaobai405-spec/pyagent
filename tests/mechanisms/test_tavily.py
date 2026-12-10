from types import SimpleNamespace as NS
from decimal import Decimal
import json
import warnings
import pytest

from python_agent.mechanisms.web.providers.tavily import TavilySearchProvider
from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore
from python_agent.mechanisms.web.providers.tavily import TavilyClient
from python_agent.mechanisms.web.service import WebService


def reply():
    return {"request_id": "tavily-request-1", "usage": {"credits": 1}, "results": [
        {"title": "Python docs", "url": "https://docs.python.org/3/", "content": "官方文档摘要"}]}


def test_tavily_separate_credits_and_usd(tmp_path):
    calls = []
    client = NS(search=lambda params: calls.append(params) or reply())
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = TavilySearchProvider(lambda: client, recorder, usd_per_credit="0.008")
    with recorder.turn():
        result = provider.search("Python docs", 3)
    assert result.provider == "tavily" and result.sources[0].title == "Python docs"
    assert calls[0]["include_usage"] is True and calls[0]["include_answer"] is False
    assert calls[0]["auto_parameters"] is False and calls[0]["search_depth"] == "basic"
    row = recorder.store.read()[0]
    assert row["record_type"] == "service" and row["provider"] == "tavily"
    assert Decimal(row["service_usage"]["credits"]) == 1
    assert row["currency"] == "USD" and Decimal(row["estimated_cost"]) == Decimal("0.008")
    assert row["provider_request_id"] == "tavily-request-1"
    report = UsageService(recorder.store, recorder).report()
    assert "0.00800000 USD" in report and "credits" in report
    assert "用量缺失 0 次" in report


@pytest.mark.parametrize("usage", [None, {}, {"credits": None}, {"credits": -1}, {"credits": True},
                                  {"credits": "1"}, {"credits": float("nan")}])
def test_missing_or_invalid_reported_usage_is_unknown(tmp_path, usage):
    recorder = UsageRecorder(UsageStore(tmp_path))
    recorder.service_request(lambda: {"usage": usage}, "tavily", usd_per_credit="0.008")
    row = recorder.store.read()[0]
    assert row["service_usage"]["credits"] is None and row["estimated_cost"] is None
    report = UsageService(recorder.store, recorder).report()
    assert "额度未知 1 次" in report and "美元费用未知 1 次" in report
    assert "用量缺失 0 次" in report


def test_credits_without_rate_are_known_but_dollar_cost_unknown(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path))
    recorder.service_request(reply, "tavily")
    row = recorder.store.read()[0]
    assert row["service_usage"]["credits"] == "1" and row["service_price"] is None
    assert row["estimated_cost"] is None
    assert "美元费用未知 1 次" in UsageService(recorder.store, recorder).report()


def test_mixed_cny_usd_and_tokens_are_not_added(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path), "https://api.xiaomimimo.com/anthropic")
    recorder.request(lambda: NS(usage=NS(input_tokens=10, output_tokens=5)), "anthropic", "mimo-v2.6-flash")
    recorder.service_request(reply, "tavily", usd_per_credit="0.008")
    report = UsageService(recorder.store, recorder).report(details=True)
    assert "¥0.00002000 CNY" in report and "0.00800000 USD" in report
    assert "¥0.00802000" not in report
    assert "输入 10" in report and "输出 5" in report
    assert "请求 2 次" in report and "用量缺失 0 次" in report


def test_failed_request_no_secrets_no_free_assumption(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path))
    def fail(_):
        raise RuntimeError("private-key-do-not-record")
    provider = TavilySearchProvider(lambda: NS(search=fail), recorder)
    result = WebService(provider).search("q")
    rows = recorder.store.read()
    assert len(rows) == 1 and rows[0]["status"] == "error"
    assert rows[0]["service_usage"]["credits"] is None
    assert "private-key" not in json.dumps(result) + recorder.store.path.read_text(encoding="utf-8")


def test_malformed_results_still_keep_consumed_credits(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = TavilySearchProvider(lambda: NS(search=lambda _: {"usage": {"credits": 2}}), recorder)
    assert WebService(provider).search("q")["status"] == "error"
    assert recorder.store.read()[0]["service_usage"]["credits"] == "2"


def test_source_normalization_and_advanced_parameters(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path))
    raw = reply()
    raw["results"] += [raw["results"][0], {"url": "javascript:alert(1)"}, {"url": "https://[bad/"},
                       {"url": "https://example.com/", "title": "x" * 600, "content": "x" * 3000}]
    calls = []
    provider = TavilySearchProvider(lambda: NS(search=lambda p: calls.append(p) or raw), recorder, depth="advanced")
    result = provider.search("q", 1)
    assert result.truncated and len(result.sources) == 1 and result.summary == ""
    assert calls[0]["search_depth"] == "advanced"
    assert recorder.store.read()[0]["service_usage"]["credits"] == "1"  # 采用报告值，不按深度猜2


class Response:
    def __init__(self, payload=None, status=200, body=None):
        self.status, self.closed = status, False
        self.body = body if body is not None else json.dumps(payload or reply()).encode()

    def read(self, limit):
        return self.body[:limit]

    def close(self):
        self.closed = True


class Connection:
    def __init__(self, response):
        self.response, self.calls, self.closed = response, [], False

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def test_https_auth_only_to_fixed_endpoint_and_connection_closed():
    conn, targets = Connection(Response()), []
    def factory(host, **kwargs):
        targets.append(host)
        return conn
    client = TavilyClient("dummy-tavily", connection_factory=factory)
    assert client.search({"query": "q"})["usage"]["credits"] == 1
    args, kwargs = conn.calls[0]
    assert targets == ["api.tavily.com"] and args == ("POST", "/search")
    assert kwargs["headers"]["Authorization"] == "Bearer dummy-tavily"
    assert json.loads(kwargs["body"]) == {"query": "q"}
    assert conn.closed and conn.response.closed


@pytest.mark.parametrize("status,body", [(401, b"secret error body"), (302, b"redirect"), (429, b"rate limit"),
    (500, b"server error"), (200, b"invalid json"), (200, b"[]"), (200, b"x" * 1000001)])
def test_http_errors_invalid_json_and_size_no_retries(status, body):
    conn = Connection(Response(status=status, body=body))
    client = TavilyClient("dummy-tavily", connection_factory=lambda *_a, **_kw: conn)
    with pytest.raises((ValueError, RuntimeError)):
        client.search({"query": "q"})
    assert len(conn.calls) == 1 and conn.closed and conn.response.closed


def test_write_failure_preserves_service_result(tmp_path, monkeypatch):
    recorder = UsageRecorder(UsageStore(tmp_path))
    monkeypatch.setattr(recorder.store, "append", lambda _: (_ for _ in ()).throw(OSError()))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert recorder.service_request(reply, "tavily")["usage"]["credits"] == 1
    assert recorder.write_failures == 1


def test_price_snapshot_is_not_recomputed_and_credits_decimal(tmp_path):
    recorder = UsageRecorder(UsageStore(tmp_path))
    recorder.service_request(lambda: {"usage": {"credits": 0.5}}, "tavily", usd_per_credit="0.0075")
    row = UsageStore(tmp_path).read()[0]
    assert row["estimated_cost"] == "0.00375" and row["service_price"]["amount"] == "0.0075"
