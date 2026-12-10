"""Use the MCP SDK's stdio subprocess transport."""

from contextlib import asynccontextmanager
import json
import os

from .docs import DOC_RESULT_KEYS, MAX_RESULT_CHARS
from .sdk import MCPConnectionError, SDKMCPClient


def format_docs_result(name, result):
    payload = result.structured_content
    result_key = DOC_RESULT_KEYS.get(name)
    if not isinstance(payload, dict) or result_key is None or not isinstance(payload.get(result_key), list):
        raise MCPConnectionError("MCP 服务返回了无法识别的工具结果。")
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > MAX_RESULT_CHARS:
        raise MCPConnectionError("MCP 工具结果超过允许的长度。")
    return encoded


class StdioMCPClient(SDKMCPClient):
    def __init__(self, command, args, cwd, *, connect_timeout=6, call_timeout=5,
                 result_formatter=format_docs_result):
        super().__init__(connect_timeout=connect_timeout, call_timeout=call_timeout,
                         result_formatter=result_formatter)
        self.command, self.args, self.cwd = command, args, cwd

    @asynccontextmanager
    async def _transport(self):
        import anyio
        from mcp import StdioServerParameters, stdio_client

        server = StdioServerParameters(command=self.command, args=self.args, cwd=self.cwd)
        peer_closed = self._peer_closed

        class ObservedReceiveStream(anyio.abc.ObjectReceiveStream):
            def __init__(self, stream):
                self.stream = stream

            async def receive(self):
                try:
                    return await self.stream.receive()
                except (anyio.EndOfStream, anyio.ClosedResourceError, anyio.BrokenResourceError):
                    peer_closed()
                    raise

            async def aclose(self):
                await self.stream.aclose()

        # The SDK owns the child lifecycle. Keep raw server stderr out of the Agent's terminal.
        with open(os.devnull, "w", encoding="utf-8") as errors:
            async with stdio_client(server, errlog=errors) as (receive, send):
                yield ObservedReceiveStream(receive), send
