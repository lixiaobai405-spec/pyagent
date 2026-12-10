"""Use the MCP SDK's Streamable HTTP transport."""

from contextlib import asynccontextmanager
from functools import partial
from urllib.parse import quote, quote_plus

from .sdk import MCPConnectionError, SDKMCPClient, format_external_result


class StreamableHTTPMCPClient(SDKMCPClient):
    def __init__(self, url, *, api_key="", key_in_query=False, connect_timeout=22, call_timeout=18):
        if api_key and (not api_key.isascii() or not api_key.isprintable() or any(ch.isspace() for ch in api_key)):
            raise MCPConnectionError("MCP API Key 含无效字符，请检查本地配置。")
        formatter = partial(format_external_result, redact=self._redact) if api_key else format_external_result
        super().__init__(connect_timeout=connect_timeout, call_timeout=call_timeout,
                         result_formatter=formatter, refresh_tools=True)
        self.url = url
        self._api_key = api_key
        self._key_in_query = key_in_query
        self._secret_forms = sorted({api_key, quote(api_key, safe=""), quote_plus(api_key)} - {""},
                                    key=len, reverse=True)

    def _redact(self, value):
        if isinstance(value, str):
            for secret in self._secret_forms:
                value = value.replace(secret, "[已脱敏]")
        elif isinstance(value, dict):
            return {self._redact(key): self._redact(item) for key, item in value.items()}
        elif isinstance(value, list):
            return [self._redact(item) for item in value]
        return value

    async def _list_tools(self, client):
        tools = await super()._list_tools(client)
        return self._redact(tools) if self._api_key else tools

    @asynccontextmanager
    async def _transport(self):
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        # Add credentials below the HTTP client so the SDK and HTTP request logs see the public URL.
        endpoint = httpx2.URL(self.url)
        api_key, key_in_query = self._api_key, self._key_in_query

        class CredentialTransport(httpx2.AsyncHTTPTransport):
            async def handle_async_request(self, request):
                if request.url != endpoint:
                    raise MCPConnectionError("带密钥的 MCP 请求只能发送到该服务的固定端点。")
                headers = request.headers.copy()
                url = request.url
                if key_in_query:
                    url = url.copy_merge_params({"key": api_key})
                else:
                    headers["Authorization"] = f"Bearer {api_key}"
                outgoing = httpx2.Request(request.method, url, headers=headers, stream=request.stream,
                                          extensions=request.extensions)
                response = await super().handle_async_request(outgoing)
                # Redirect locations may contain the original query string, including the key.
                if response.is_redirect:
                    response.headers.pop("location", None)
                return response

        async def bound_session_termination(request):
            if request.method == "DELETE":
                request.extensions["timeout"] = httpx2.Timeout(4.0).as_dict()

        timeout = httpx2.Timeout(5.0, read=60.0)
        transport = CredentialTransport(trust_env=False) if api_key else None
        async with httpx2.AsyncClient(timeout=timeout, trust_env=False, transport=transport,
                                      event_hooks={"request": [bound_session_termination]}) as http:
            async with streamable_http_client(self.url, http_client=http) as streams:
                yield streams
