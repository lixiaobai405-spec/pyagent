# tests/llm/test_providers.py
import json
import os

import anthropic
import httpx2
import openai
import pytest

from python_agent.config import ConfigError, Settings
from python_agent.llm.anthropic import AnthropicModel
from python_agent.llm.openai import OpenAIModel
from python_agent.llm.providers import provider_for
from python_agent.llm.recovery import OpenAIProxyError, RecoveryPolicy, RecoveryState


class StubClient:
    def close(self):
        pass


def settings(tmp_path, **overrides):
    values = {"workspace": tmp_path, "model": "m", "api_key": "k"}
    values.update(overrides)
    return Settings(**values)


def test_anthropic_is_the_default_provider(tmp_path):
    provider = provider_for(settings(tmp_path))
    assert isinstance(provider.create_model(StubClient(), settings(tmp_path)), AnthropicModel)


def test_openai_provider_builds_openai_model(tmp_path):
    current = settings(tmp_path, protocol="openai", keep_reasoning=False)
    model = provider_for(current).create_model(StubClient(), current)
    assert isinstance(model, OpenAIModel) and model.keep_reasoning is False


def test_unknown_protocol_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        provider_for(settings(tmp_path, protocol="gemini"))


@pytest.mark.parametrize("protocol", ["anthropic", "openai", "openai_responses"])
def test_legacy_provider_leaves_sdk_transport_defaults(tmp_path, monkeypatch, protocol):
    def create_sdk_client(**kwargs):
        assert "http_client" not in kwargs
        return StubClient()

    def unexpected_transport(**kwargs):
        pytest.fail("The application injected dedicated transport into a legacy provider")

    monkeypatch.setattr(anthropic, "Anthropic", create_sdk_client)
    monkeypatch.setattr(openai, "OpenAI", create_sdk_client)
    monkeypatch.setattr(openai, "DefaultHttpx2Client", unexpected_transport)
    current = settings(tmp_path, protocol=protocol)
    assert isinstance(provider_for(current).create_client(current), StubClient)


@pytest.mark.parametrize("protocol", ["openai", "openai_responses"])
def test_openai_explicit_proxy_only_sets_its_own_transport(tmp_path, monkeypatch, protocol):
    proxy_url = "http://127.0.0.1:7890"
    sdk_client, transport = StubClient(), StubClient()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("NO_PROXY", "*")

    def create_proxy_transport(**kwargs):
        assert kwargs == {"proxy": proxy_url, "trust_env": False}
        return transport

    def create_sdk_client(**kwargs):
        assert kwargs == {"api_key": "k", "base_url": "https://api.openai.com/v1",
                          "timeout": 19, "max_retries": 0, "http_client": transport}
        return sdk_client

    monkeypatch.setattr(openai, "DefaultHttpx2Client", create_proxy_transport)
    monkeypatch.setattr(openai, "OpenAI", create_sdk_client)
    current = settings(tmp_path, protocol=protocol, base_url="https://api.openai.com/v1",
                       api_timeout=19, proxy_url=proxy_url)
    assert provider_for(current).create_client(current) is sdk_client
    assert os.environ["HTTP_PROXY"] == "http://127.0.0.1:8888"
    assert os.environ["NO_PROXY"] == "*"


@pytest.mark.parametrize("protocol", ["openai", "openai_responses"])
@pytest.mark.parametrize("error_type", [
    httpx2.ProxyError, httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.RemoteProtocolError,
])
def test_explicit_proxy_connection_failure_is_safe_and_stops_recovery(
        tmp_path, monkeypatch, protocol, error_type):
    attempts = []
    unsafe_detail = "HTTP 429 proxy http://user:synthetic-password@127.0.0.1:7890"

    def handler(request):
        attempts.append(request.url.path)
        raise error_type(unsafe_detail)

    transport = httpx2.Client(transport=httpx2.MockTransport(handler))
    monkeypatch.setattr(openai, "DefaultHttpx2Client", lambda **kwargs: transport)
    current = settings(tmp_path, protocol=protocol, base_url="https://api.openai.com/v1",
                       proxy_url="http://127.0.0.1:7890")
    provider = provider_for(current)
    policy = RecoveryPolicy("fallback", sleep=lambda _: pytest.fail("Proxy failure retried"))
    with provider.create_client(current) as client:
        model = provider.create_model(client, current)
        with pytest.raises(OpenAIProxyError, match="proxy_url") as exc_info:
            policy.call(lambda name: model.complete([], model=name), RecoveryState("m"))
    assert unsafe_detail not in str(exc_info.value)
    assert "synthetic-password" not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__context__ is None
    assert attempts == ["/v1/responses" if protocol == "openai_responses" else "/v1/chat/completions"]
    assert transport.is_closed


def test_explicit_proxy_transport_closes_if_sdk_creation_fails(tmp_path, monkeypatch):
    transport = httpx2.Client(transport=httpx2.MockTransport(lambda _: pytest.fail("Network request")))
    monkeypatch.setattr(openai, "DefaultHttpx2Client", lambda **kwargs: transport)

    def reject_client(**kwargs):
        raise ValueError("SDK rejected settings")

    monkeypatch.setattr(openai, "OpenAI", reject_client)
    current = settings(tmp_path, protocol="openai_responses", proxy_url="http://127.0.0.1:7890")
    with pytest.raises(ValueError, match="SDK rejected settings"):
        provider_for(current).create_client(current)
    assert transport.is_closed


def test_explicit_proxy_transport_constructor_error_does_not_reveal_url(tmp_path, monkeypatch):
    unsafe_url = "http://user:synthetic-proxy-password@127.0.0.1:7890"

    def fail(**kwargs):
        raise httpx2.InvalidURL(kwargs["proxy"])

    monkeypatch.setattr(openai, "DefaultHttpx2Client", fail)
    current = settings(tmp_path, protocol="openai_responses", proxy_url=unsafe_url)
    with pytest.raises(ConfigError, match="proxy_url") as exc_info:
        provider_for(current).create_client(current)
    assert unsafe_url not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__context__ is None


@pytest.mark.parametrize("failure", ["rate limit", "read timeout"])
def test_openai_requests_keep_normal_recovery_through_the_same_proxy(tmp_path, monkeypatch, failure):
    attempts, delays = [], []

    def handler(request):
        attempts.append(json.loads(request.content)["model"])
        if len(attempts) <= 2:
            if failure == "read timeout":
                raise httpx2.ReadTimeout("timed out waiting for upstream response")
            return httpx2.Response(429, json={"error": {"message": "Too many requests"}})
        message = {"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": "ok", "annotations": []}]}
        return httpx2.Response(200, json={"id": "resp_1", "object": "response", "model": "m",
                                          "status": "completed", "output": [message]})

    transport = httpx2.Client(transport=httpx2.MockTransport(handler))
    monkeypatch.setattr(openai, "DefaultHttpx2Client", lambda **kwargs: transport)
    current = settings(tmp_path, protocol="openai_responses", base_url="https://api.openai.com/v1",
                       proxy_url="http://127.0.0.1:7890")
    provider = provider_for(current)
    policy = RecoveryPolicy("fallback", sleep=delays.append)
    with provider.create_client(current) as client:
        model = provider.create_model(client, current)
        assert policy.call(lambda name: model.complete([], model=name), RecoveryState("m")).text == "ok"
    assert attempts == ["m", "m", "m"]
    assert len(delays) == 2


@pytest.mark.parametrize(("protocol", "credential_field"), [
    ("openai_responses", "api_key"), ("openai", "api_key"),
    ("anthropic", "api_key"), ("anthropic", "auth_token"),
])
@pytest.mark.parametrize("named_model", [True, False])
def test_model_credentials_on_actual_sdk_requests(
        tmp_path, monkeypatch, protocol, credential_field, named_model):
    is_openai = protocol != "anthropic"
    sdk = openai if is_openai else anthropic
    sdk_name = "OpenAI" if is_openai else "Anthropic"
    original_client = getattr(sdk, sdk_name)
    env_name = f"{sdk_name.upper()}_CUSTOM_HEADERS"
    ambient = ("Authorization: Bearer ambient-first\n"
               "aUtHoRiZaTiOn: Bearer ambient-second\n"
               "x-api-key: ambient-key\n"
               "X-API-KEY: ambient-key-again\n"
               "OpenAI-Organization: ambient-org-header\n"
               "oPeNaI-OrGaNiZaTiOn: ambient-org-mixed\n"
               "X-Request-Source: offline")
    monkeypatch.setenv(env_name, ambient)
    monkeypatch.setenv("OPENAI_ORG_ID", "ambient-org-variable")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "ambient-project-variable")
    sent_headers = []

    def respond(request):
        sent_headers.append(request.headers)
        return httpx2.Response(400, json={"error": {"message": "Offline test"}})

    def create_sdk_client(**kwargs):
        selected_transport = kwargs.pop("http_client", None)
        if selected_transport is not None:
            selected_transport.close()
        return original_client(**kwargs, http_client=httpx2.Client(transport=httpx2.MockTransport(respond)))

    monkeypatch.setattr(sdk, sdk_name, create_sdk_client)
    credentials = {"api_key": "", credential_field: "selected-key"}
    current = settings(tmp_path, protocol=protocol, named_model=named_model,
                       base_url="https://sdk.test/v1", **credentials)
    provider = provider_for(current)
    with provider.create_client(current) as client:
        model = provider.create_model(client, current)
        with pytest.raises(sdk.BadRequestError):
            model.complete([{"role": "user", "content": "hello"}])

    headers, = sent_headers
    assert headers["x-request-source"] == "offline"
    assert os.environ[env_name] == ambient
    if named_model:
        assert headers.get_list("authorization") == ["Bearer selected-key"]
        assert "x-api-key" not in headers
        assert "openai-organization" not in headers
        assert "openai-project" not in headers
    else:
        assert headers.get_list("authorization") == ["Bearer ambient-second"]
        assert headers["x-api-key"] == "ambient-key-again"
        if is_openai:
            assert headers["openai-organization"] == "ambient-org-mixed"
            assert headers["openai-project"] == "ambient-project-variable"


@pytest.mark.parametrize("protocol", ["anthropic", "openai", "openai_responses"])
@pytest.mark.parametrize("proxy_url", [None, "http://127.0.0.1:7890"])
def test_named_client_uses_its_route_without_reading_environment_proxy(tmp_path, monkeypatch, protocol, proxy_url):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:19191")

    def unexpected_environment_proxy():
        pytest.fail("named model attempted to inherit proxy environment")

    monkeypatch.setattr("anthropic._base_client.get_environment_proxies", unexpected_environment_proxy)
    monkeypatch.setattr("httpx2._client.get_environment_proxies", unexpected_environment_proxy)
    selected = settings(tmp_path, protocol=protocol, named_model=True,
                        base_url="https://sdk.test", proxy_url=proxy_url)
    with provider_for(selected).create_client(selected) as client:
        assert client._client.trust_env is False
        transport = client._client._transport_for_url(httpx2.URL("https://sdk.test/"))
        assert type(transport._pool).__name__ == ("HTTPProxy" if proxy_url else "ConnectionPool")
