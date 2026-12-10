"""Reuse an MCP SDK session from the Agent's synchronous tool executor."""

import asyncio
from concurrent.futures import Future
from contextlib import suppress
import json
import threading


class MCPConnectionError(RuntimeError):
    """MCP failure safe to report without raw provider logs or responses."""


def format_external_result(_name, result, *, redact=None):
    payload = result.structured_content
    if payload is None:
        texts = [item.text for item in result.content if item.type == "text"]
        if not texts:
            raise MCPConnectionError("MCP 工具未返回可读的文本或结构化数据。")
        payload = {"text": texts}
        if len(texts) == 1:
            try:
                decoded = json.loads(texts[0])
            except (ValueError, RecursionError):
                pass
            else:
                if isinstance(decoded, dict):
                    payload = decoded
    if redact is not None:
        payload = redact(payload)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    limit = 24000
    if len(encoded) <= limit:
        return encoded
    if isinstance(payload.get("results"), list):
        bounded = {"truncated": True, "results": []}
        remaining = limit - len(json.dumps(bounded, ensure_ascii=False, separators=(",", ":")))
        for item in payload["results"]:
            remaining -= len(json.dumps(item, ensure_ascii=False, separators=(",", ":"))) + 1
            if remaining < 0:
                break
            bounded["results"].append(item)
        if bounded["results"]:
            return json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))
    # Preserve a valid JSON result even when the provider returns a long document.
    low, high = 0, limit
    while low < high:
        middle = (low + high + 1) // 2
        preview = json.dumps({"truncated": True, "preview": encoded[:middle]}, ensure_ascii=False)
        if len(preview) <= limit:
            low = middle
        else:
            high = middle - 1
    return json.dumps({"truncated": True, "preview": encoded[:low]}, ensure_ascii=False)


class SDKMCPClient:
    def __init__(self, *, connect_timeout, call_timeout, result_formatter, refresh_tools=False):
        self.connect_timeout, self.call_timeout = connect_timeout, call_timeout
        self._format_result = result_formatter
        self._refresh_tools = refresh_tools
        self.tools_changed = threading.Event()
        self._ready = Future()
        self._closing = threading.Event()
        self._loop = None
        self._client = None
        self._thread = threading.Thread(target=self._run, name="mcp-sdk", daemon=True)
        self.tools = []
        self.protocol_version = None

    @property
    def is_open(self):
        return self._client is not None and self._thread.is_alive() and not self._closing.is_set()

    @property
    def is_closed(self):
        return not self._thread.is_alive()

    def start(self):
        self._thread.start()
        try:
            self.tools = self._ready.result(timeout=self.connect_timeout + 1)
        except BaseException as error:
            with suppress(MCPConnectionError):
                self.close()
            if isinstance(error, TimeoutError):
                raise TimeoutError("MCP 服务启动或发现工具超时。") from None
            raise
        return self

    def _run(self):
        try:
            asyncio.run(self._serve())
        except ImportError:
            if not self._ready.done():
                self._ready.set_exception(MCPConnectionError("缺少官方 MCP SDK，请安装项目的 mcp 扩展。"))
        except (MCPConnectionError, TimeoutError) as error:
            if not self._ready.done():
                self._ready.set_exception(error)
        except Exception:
            if not self._ready.done():
                self._ready.set_exception(MCPConnectionError("MCP 服务启动或协议通信失败。"))
        finally:
            self._client = None
            if not self._ready.done():
                self._ready.set_exception(MCPConnectionError("MCP 服务连接已结束。"))

    async def _receive_message(self, message):
        from mcp import types

        if self._refresh_tools and isinstance(message, types.ToolListChangedNotification):
            self.tools_changed.set()

    async def _list_tools(self, client):
        import anyio

        tools, cursor = [], None
        with anyio.fail_after(self.connect_timeout):
            for _ in range(16):
                page = await client.list_tools(cursor=cursor)
                tools.extend({"name": tool.name, "description": tool.description or "",
                              "inputSchema": tool.input_schema} for tool in page.tools)
                cursor = page.next_cursor
                if cursor is None:
                    return tools
        raise MCPConnectionError("MCP 工具目录超过允许的页数。")

    def _peer_closed(self):
        self._closing.set()
        self._stop.set()

    async def _serve(self):
        import anyio
        from mcp import Client

        self._stop = asyncio.Event()
        with anyio.CancelScope() as scope:
            self._startup_scope = scope
            self._loop = asyncio.get_running_loop()
            if self._closing.is_set():
                return
            async with Client(self._transport(), cache=None, message_handler=self._receive_message,
                              read_timeout_seconds=max(self.call_timeout, self.connect_timeout) + 2) as client:
                try:
                    tools = await self._list_tools(client)
                except TimeoutError:
                    self._ready.set_exception(TimeoutError("MCP 服务启动或发现工具超时。"))
                    return
                self.protocol_version = client.protocol_version
                self._client = client
                self._ready.set_result(tools)
                await self._stop.wait()

    async def _call(self, client, name, arguments):
        import anyio
        from mcp import MCPError
        from mcp_types import CONNECTION_CLOSED, REQUEST_TIMEOUT

        with anyio.fail_after(self.call_timeout):
            try:
                result = await client.call_tool(name, arguments)
            except MCPError as error:
                if error.code == REQUEST_TIMEOUT:
                    raise TimeoutError from None
                if not self._refresh_tools or error.code == CONNECTION_CLOSED or error.message == "Session terminated":
                    raise
                self.tools_changed.set()
                raise MCPConnectionError("MCP 服务拒绝了调用，工具目录将重新发现。") from None
        if result.is_error:
            if self._refresh_tools:
                self.tools_changed.set()
            raise MCPConnectionError("MCP 服务拒绝了本次工具调用，请检查参数。")
        return result

    def _submit(self, operation, *args, timeout, label):
        client = self._client
        if client is None or not self.is_open:
            raise MCPConnectionError("MCP 服务已断开，请手动重新连接。")
        request = operation(client, *args)
        try:
            future = asyncio.run_coroutine_threadsafe(request, self._loop)
        except RuntimeError:
            request.close()
            self.close()
            raise MCPConnectionError("MCP 服务已断开，请手动重新连接。") from None
        try:
            return future.result(timeout=timeout + 1)
        except TimeoutError:
            self.close()
            raise TimeoutError(f"MCP {label}超时，连接已关闭，请手动重新连接。") from None
        except KeyboardInterrupt:
            self.close()
            raise
        except MCPConnectionError:
            raise
        except Exception:
            self.close()
            raise MCPConnectionError("MCP 服务通信中断，连接已关闭，请手动重新连接。") from None

    def call_tool(self, name, arguments):
        result = self._submit(self._call, name, arguments, timeout=self.call_timeout, label="工具调用")
        return self._format_result(name, result)

    def refresh(self):
        self.tools_changed.clear()
        self.tools = self._submit(self._list_tools, timeout=self.connect_timeout, label="工具发现")

    def close(self):
        self._closing.set()
        loop = self._loop
        if loop is not None and not loop.is_closed():
            def stop():
                if not self._ready.done():
                    self._startup_scope.cancel()
                self._stop.set()

            try:
                loop.call_soon_threadsafe(stop)
            except RuntimeError:
                pass  # event loop already finished
        if self._thread.ident is not None:
            self._thread.join(timeout=8)
            if self._thread.is_alive():
                raise MCPConnectionError("MCP 连接关闭超时。")
