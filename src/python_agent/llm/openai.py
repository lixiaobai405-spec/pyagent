"""OpenAI SDK 客户端、代理传输与 Chat Completions 协议适配。"""

from functools import partial
from ssl import SSLError

from ..config import ConfigError
from .headers import named_model_headers
from .recovery import OpenAIProxyError
from .translate import from_openai_response, to_openai_messages, to_openai_tools


def _create_proxy_transport(proxy_url):
    from httpx2 import InvalidURL
    from openai import DefaultHttpx2Client

    try:
        return DefaultHttpx2Client(proxy=proxy_url, trust_env=False)
    except (InvalidURL, ValueError):
        pass
    raise ConfigError("OpenAI 代理配置无效。请检查 models.toml 中的 proxy_url。") from None


def create_client(settings):
    from openai import OpenAI, omit
    credential = settings.api_key or settings.auth_token
    options = {"api_key": credential, "base_url": settings.base_url,
               "timeout": settings.api_timeout, "max_retries": 0}
    if settings.named_model:
        options["default_headers"] = named_model_headers("OPENAI_CUSTOM_HEADERS", credential, omit)
    if settings.proxy_url is None and not settings.named_model:
        return OpenAI(**options)

    transport = _create_proxy_transport(settings.proxy_url)
    try:
        return OpenAI(**options, http_client=transport)
    except BaseException:
        transport.close()
        raise


def _is_proxy_connection_error(error):
    from httpx2 import ConnectError, ConnectTimeout, ProxyError, RemoteProtocolError
    from openai import APIConnectionError

    failures = (ProxyError, ConnectError, ConnectTimeout, RemoteProtocolError, SSLError)
    if isinstance(error, failures):
        return True
    if not isinstance(error, APIConnectionError):
        return False

    # The SDK wraps transport failures. Read timeouts and HTTP statuses
    # still use the existing recovery policy.
    seen = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, failures):
            return True
        seen.add(id(error))
        if error.__cause__ is not None or error.__suppress_context__:
            error = error.__cause__
        else:
            error = error.__context__
    return False


def _request_via_proxy(call):
    try:
        return call()
    except Exception as exc:
        if not _is_proxy_connection_error(exc):
            raise
    # Drop the SDK exception, which can contain proxy credentials and request data.
    raise OpenAIProxyError() from None


def request_openai(call, recorder, protocol, model, *, proxy_configured, payload=None):
    if proxy_configured:
        call = partial(_request_via_proxy, call)
    return recorder.request(call, protocol, model, payload=payload) if recorder else call()


class OpenAIModel:
    def __init__(self, client, model_name, keep_reasoning=True, recorder=None, *, proxy_configured=False):
        self.client = client
        self.model_name = model_name
        self.keep_reasoning = keep_reasoning
        self.recorder = recorder
        self.proxy_configured = proxy_configured

    def _request(self, params):
        call = lambda: self.client.chat.completions.create(**params)
        return request_openai(call, self.recorder, "openai", params["model"],
                              proxy_configured=self.proxy_configured, payload=params)

    def _create(self, params):
        try:
            return self._request(params)
        except Exception as exc:
            if "max_completion_tokens" not in str(exc):
                raise
            retry = {key: value for key, value in params.items() if key != "max_tokens"}
            retry["max_completion_tokens"] = params["max_tokens"]
            return self._request(retry)

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        params = {"model": model or self.model_name,
                  "messages": to_openai_messages(messages, system=system, keep_reasoning=self.keep_reasoning),
                  "max_tokens": max_tokens}
        if tools:
            params["tools"] = to_openai_tools(tools)
        return from_openai_response(self._create(params), keep_reasoning=self.keep_reasoning)
