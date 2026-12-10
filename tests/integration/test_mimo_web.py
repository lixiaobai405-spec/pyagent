import json
from types import SimpleNamespace as NS

import httpx2
from openai import OpenAI
import pytest

from python_agent.config import ConfigError, Settings
from python_agent.mechanisms.web.service import WebService
from python_agent.mechanisms.web.providers.mimo import MimoSearchProvider
from python_agent.mechanisms.usage import UsageRecorder, UsageStore
from conftest import response


def raw_reply():
    return {"id": "search_test", "object": "chat.completion", "created": 1, "model": "mimo-v2.6-flash",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "官方资料总结",
                         "annotations": [{"type": "url_citation", "title": "官方", "url": "https://example.com/", "summary": "正文摘要"}]}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                      "prompt_tokens_details": {"cached_tokens": 0}, "web_search_usage": {"tool_usage": 1, "page_usage": 1}}}


def test_anthropic_main_calls_mimo_search_and_returns_tool_result(make_session):
    session = make_session([response(tools=[("s1", "web_search", {"query": "Python docs"})]),
                            response("根据来源回答")], enable_web=True)
    calls, closed = [], []
    def create(**kwargs):
        calls.append(kwargs)
        # 正式 SDK 会转对象；此处响应字典也应得到同样的结果。
        return raw_reply()
    session.components.web.provider.client_factory = lambda: NS(chat=NS(completions=NS(create=create)), close=lambda: closed.append(True))
    result = session.submit("PRIVATE_MAIN_CONTEXT: 查一下 Python docs")
    assert result.text == "根据来源回答" and result.status == "allow"
    assert "PRIVATE_MAIN_CONTEXT" not in json.dumps(calls)
    assert "https://example.com/" in session.history[2]["content"][0]["content"]
    rows = session.components.usage.records()
    assert len(rows) == 3 and {r["purpose"] for r in rows} == {"main", "web_search"}
    assert len({r["turn_id"] for r in rows}) == 1
    assert {r["protocol"] for r in rows} == {"anthropic", "openai"}
    assert session.components.settings.protocol == "anthropic"
    session.close()
    assert closed == [True]


def test_real_sdk_mock_transport_mimo_search(tmp_path):
    requests = []
    def handle(request):
        requests.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        return httpx2.Response(200, json=raw_reply())
    client = OpenAI(api_key="offline-dummy", base_url="https://api.xiaomimimo.com/v1", max_retries=0,
                    http_client=httpx2.Client(transport=httpx2.MockTransport(handle)))
    recorder = UsageRecorder(UsageStore(tmp_path))
    provider = MimoSearchProvider(lambda: client, recorder)
    try:
        result = provider.search("Python docs", 5)
        assert len(result.sources) == 1
        assert requests[0]["thinking"] == {"type": "disabled"}
        assert requests[0]["tools"][0]["force_search"] is True
        assert recorder.store.read()[0]["plugin_estimated_cost"] == "0.016"
    finally:
        provider.close()


def test_web_disabled_by_default_and_lazy_client(make_session):
    session = make_session([])
    assert session.components.web is None
    assert "web_search" not in {s["name"] for s in session.components.registry.schemas()}
    session = make_session([], enable_web=True)
    assert session.components.web.provider._client is None


@pytest.mark.parametrize("url", ["https://api.deepseek.com/anthropic", "https://evil.example/v1",
    "https://token-plan-cn.xiaomimimo.com/v1", "https://api.xiaomimimo.com.evil/anthropic"])
def test_foreign_primary_credentials_not_reused(tmp_path, url):
    service = WebService.from_settings(Settings(tmp_path, api_key="must-not-forward", base_url=url),
                                       UsageRecorder(UsageStore(tmp_path)))
    with pytest.raises(ValueError, match="MIMO_SEARCH_API_KEY"):
        service.provider.client_factory()


def test_official_primary_key_reused_and_dedicated_key_wins(tmp_path, monkeypatch):
    captured = []
    monkeypatch.setattr("python_agent.mechanisms.web.service.create_client",
                        lambda key, timeout: captured.append(key) or NS())
    recorder = UsageRecorder(UsageStore(tmp_path))
    settings = Settings(tmp_path, base_url="https://api.xiaomimimo.com/anthropic", api_key="dummy-main")
    WebService.from_settings(settings, recorder).provider.client_factory()
    from dataclasses import replace
    WebService.from_settings(replace(settings, mimo_search_api_key="dummy-search"), recorder).provider.client_factory()
    assert captured == ["dummy-main", "dummy-search"]


def test_config_fields_and_secrets_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("ENABLE_WEB", "true")
    monkeypatch.setenv("MIMO_SEARCH_API_KEY", "secret-value")
    monkeypatch.setenv("WEB_SEARCH_MAX_KEYWORDS", "2")
    current = Settings.load(tmp_path)
    assert current.enable_web and current.web_search_max_keywords == 2
    assert "secret-value" not in repr(current)
    current.validate(require_credentials=False)


@pytest.mark.parametrize("kwargs", [{"web_timeout": float("nan")}, {"web_timeout": 0},
    {"web_search_max_keywords": 0}, {"web_search_max_keywords": 4},
    {"enable_web": True, "web_search_model": "unrecognized"}])
def test_invalid_web_settings(tmp_path, kwargs):
    with pytest.raises(ConfigError):
        Settings(tmp_path, **kwargs).validate(require_credentials=False)
