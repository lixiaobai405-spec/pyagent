from dataclasses import replace
import json
from types import SimpleNamespace as NS

import pytest

from conftest import response
from python_agent.config import Settings, ConfigError
from python_agent.mechanisms.usage import UsageRecorder, UsageStore
from python_agent.mechanisms.web.service import WebService
from python_agent.mechanisms.web.providers.mimo import MimoSearchProvider
from python_agent.mechanisms.web.providers.tavily import TavilySearchProvider


def test_anthropic_main_uses_tavily_with_same_fetch_and_turn(make_session):
    session = make_session([response(tools=[("search-1", "web_search", {"query": "Python docs"})]), response("有来源的回答")],
                           enable_web=True, web_search_provider="tavily")
    calls = []
    session.components.web.provider.client_factory = lambda: NS(search=lambda params: calls.append(params) or {
        "results": [{"url": "https://docs.python.org/3/", "title": "Python", "content": "docs"}], "usage": {"credits": 1}})
    assert session.submit("PRIVATE_CONTEXT only query should leave: Python docs").status == "allow"
    assert "PRIVATE_CONTEXT" not in json.dumps(calls)
    rows = session.components.usage.records()
    assert len(rows) == 3 and len({r["turn_id"] for r in rows}) == 1
    assert len([r for r in rows if r.get("record_type") == "service"]) == 1
    assert "https://docs.python.org/3/" in session.history[2]["content"][0]["content"]
    report = session.submit("/usage session --details").text
    assert "模型 2 次 | 独立搜索服务 1 次" in report
    assert "用量缺失 0 次" in report and "美元费用未知 1 次" in report
    assert session.components.registry.get("web_fetch") is not None
    assert session.components.settings.protocol == "anthropic"


def test_provider_switch_and_credentials_isolation(tmp_path, monkeypatch):
    recorder = UsageRecorder(UsageStore(tmp_path))
    settings = Settings(tmp_path, enable_web=True, api_key="dummy-primary", mimo_search_api_key="dummy-mimo")
    assert isinstance(WebService.from_settings(settings, recorder).provider, MimoSearchProvider)
    selected = WebService.from_settings(replace(settings, web_search_provider="tavily"), recorder)
    assert isinstance(selected.provider, TavilySearchProvider)
    with pytest.raises(ValueError, match="TAVILY_API_KEY"):
        selected.provider.client_factory()
    # Tavily factory只拿自己的密钥。
    captured = []
    monkeypatch.setattr("python_agent.mechanisms.web.service.TavilyClient", lambda key, timeout: captured.append(key) or NS())
    WebService.from_settings(replace(settings, web_search_provider="tavily", tavily_api_key="dummy-tavily"), recorder).provider.client_factory()
    assert captured == ["dummy-tavily"]


def test_config_loading_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_PROVIDER", " TAVILY ")
    monkeypatch.setenv("TAVILY_API_KEY", "secret-tavily")
    monkeypatch.setenv("TAVILY_SEARCH_DEPTH", "advanced")
    monkeypatch.setenv("TAVILY_USD_PER_CREDIT", "0.008")
    settings = Settings.load(tmp_path)
    settings.validate(require_credentials=False)
    assert settings.web_search_provider == "tavily" and settings.tavily_search_depth == "advanced"
    assert settings.tavily_usd_per_credit == "0.008" and "secret-tavily" not in repr(settings)


@pytest.mark.parametrize("kwargs", [{"web_search_provider": "unknown"}, {"tavily_search_depth": "auto"},
    {"tavily_usd_per_credit": "NaN"}, {"tavily_usd_per_credit": "Infinity"},
    {"tavily_usd_per_credit": "0"}, {"tavily_usd_per_credit": "-1"}, {"tavily_usd_per_credit": "bad"}])
def test_invalid_config_rejected(tmp_path, kwargs):
    with pytest.raises(ConfigError):
        Settings(tmp_path, **kwargs).validate(require_credentials=False)


def test_mimo_model_option_does_not_block_tavily(tmp_path):
    Settings(tmp_path, enable_web=True, web_search_provider="tavily", web_search_model="unused-model").validate(require_credentials=False)
