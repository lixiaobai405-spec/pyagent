from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
import threading

import pytest

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.mechanisms.mcp.http import StreamableHTTPMCPClient
from python_agent.session import AgentSession


pytestmark = pytest.mark.skipif(find_spec("mcp") is None, reason="Requires the optional MCP SDK")
SEARCH = "mcp__microsoft_learn__microsoft_docs_search"
WEATHER = "mcp__ibm_weather__interpret_weather_code"
AMAP = "mcp__amap_maps__maps_geo"
CONTEXT7 = "mcp__context7__resolve-library-id"


@contextmanager
def serve_learn_fixture(*, fail_first=False, hold=False, notify=False):
    requests, release = [], threading.Event()
    revision = 1

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body=b"", session_id=None, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if session_id is not None:
                self.send_header("Mcp-Session-Id", session_id)
            self.end_headers()
            if body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Expected when the client times out first.

        def do_GET(self):
            self.reply(405)

        def do_DELETE(self):
            requests.append(("DELETE", self.headers.get("Mcp-Session-Id")))
            self.reply(204)

        def do_POST(self):
            nonlocal revision
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = message["method"]
            requests.append((method, self.headers.get("Authorization")))
            if "id" not in message:
                self.reply(202)
                return
            output = {"jsonrpc": "2.0", "id": message["id"]}
            if method == "initialize":
                output["result"] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                    "serverInfo": {"name": "learn_fixture", "version": "1"}}
            elif method == "tools/list":
                query = {"type": "object", "properties": {"query": {"type": "string"}}}
                tools = [{"name": "microsoft_docs_search", "description": f"Search v{revision}", "inputSchema": query},
                         {"name": "unknown_write", "inputSchema": {"type": "object"}}]
                output["result"] = {"tools": tools}
            elif method == "tools/call" and fail_first and revision == 1:
                revision = 2
                output["error"] = {"code": -32602, "message": "Schema changed"}
            elif method == "tools/call":
                if hold:
                    release.wait(5)
                payload = {"results": [{"title": "Timer trigger", "url": "https://learn.microsoft.com/azure/"}]}
                output["result"] = {"content": [], "structuredContent": payload}
                if notify and revision == 1:
                    revision = 2
                    notification = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
                    events = "".join(f"data: {json.dumps(event)}\n\n" for event in (notification, output))
                    self.reply(200, events.encode(), content_type="text/event-stream")
                    return
            else:
                output["error"] = {"code": -32601, "message": "Method not found"}
            self.reply(200, json.dumps(output).encode(), "test-session" if method == "initialize" else None)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/mcp", requests
        finally:
            release.set()
            server.shutdown()
            thread.join(timeout=2)


def make_session(root, *responses):
    model = FakeModel(responses)
    return AgentSession(Settings(workspace=root, model="offline", enable_memory=False),
                        model=model, trace_enabled=True), model


def last_tool_result(model):
    return model.calls[-1]["messages"][-1]["content"][0]["content"]


def test_learn_refreshes_schema_and_traces_calls(tmp_path):
    search = tool_response(SEARCH, {"query": "Azure Functions"})
    session, model = make_session(tmp_path, search, "Please retry", search, "Found documentation")
    with serve_learn_fixture(fail_first=True) as (url, requests), session:
        manager = session.components.mcp
        manager.external_factories["microsoft_learn"] = lambda: StreamableHTTPMCPClient(url, connect_timeout=4)
        assert SEARCH not in session.components.registry.names()
        assert "Streamable HTTP" in session.submit("/mcp connect microsoft_learn").text
        assert session.submit("/mcp connect microsoft_learn https://example.invalid").status == "status"
        assert not model.calls
        connect_id = session.components.trace.latest_id
        assert "mcp_connect" in session.submit(f"/trace {connect_id} 01").text
        assert session.components.permissions.mcp_policies[SEARCH] == "allow"
        assert "mcp__microsoft_learn__unknown_write" not in session.components.registry.names()
        assert session.submit("Search docs").text == "Please retry"
        assert "工具目录将重新发现" in last_tool_result(model)
        assert [item for item in model.calls[1]["tools"] if item["name"] == SEARCH][0]["description"] == "Search v2"
        assert session.submit("Search again").text == "Found documentation"
        assert json.loads(last_tool_result(model))["results"][0]["title"] == "Timer trigger"
        assert f"{SEARCH} | 完成" in session.submit("/trace").text
        assert "已断开" in session.submit("/mcp disconnect microsoft_learn").text
        assert SEARCH not in session.components.registry.names()
        assert SEARCH not in session.components.permissions.mcp_policies
        assert requests.count(("tools/list", None)) == 2
        assert requests[-1] == ("DELETE", "test-session")
        assert all(header is None for method, header in requests if method != "DELETE")


def test_learn_timeout_removes_tools_and_releases_http_session(tmp_path):
    session, model = make_session(tmp_path, tool_response(SEARCH, {"query": "slow"}), "Recovered")
    with serve_learn_fixture(hold=True) as (url, requests), session:
        manager = session.components.mcp
        manager.external_factories["microsoft_learn"] = lambda: StreamableHTTPMCPClient(
            url, connect_timeout=4, call_timeout=0.3)
        assert SEARCH in session.submit("/mcp connect microsoft_learn").text
        client = manager.connected["microsoft_learn"]
        assert session.submit("Try a slow request").text == "Recovered"
        assert "超时" in last_tool_result(model)
        assert f"{SEARCH} | 超时" in session.submit("/trace --failed").text
        assert SEARCH not in session.components.registry.names()
        assert ("DELETE", "test-session") in requests and client.is_closed


def test_learn_refreshes_after_tool_list_notification(tmp_path):
    session, model = make_session(tmp_path, tool_response(SEARCH, {"query": "Azure"}), "Found it")
    with serve_learn_fixture(notify=True) as (url, requests), session:
        session.components.mcp.external_factories["microsoft_learn"] = lambda: StreamableHTTPMCPClient(
            url, connect_timeout=4)
        assert SEARCH in session.submit("/mcp connect microsoft_learn").text
        assert session.submit("Find the Azure docs").text == "Found it"
        assert [tool["description"] for tool in model.calls[1]["tools"] if tool["name"] == SEARCH] == ["Search v2"]
        assert requests.count(("tools/list", None)) == 2


def test_amap_requires_own_key_before_receiving_tools(tmp_path):
    session, model = make_session(tmp_path)
    with session:
        assert "amap_maps 未连接" in session.submit("/mcp list").text
        result = session.submit("/mcp connect amap_maps")
        assert result.status == "error" and "AMAP_MAPS_API_KEY" in result.reason
        assert not model.calls and AMAP not in session.components.registry.names()
        assert "amap_maps" not in session.components.mcp.connected


@pytest.mark.parametrize("context7_key", ["", "test-context7-credential"])
def test_map_and_library_mcp_use_fixed_endpoints_and_separate_keys(tmp_path, monkeypatch, caplog, context7_key):
    import httpx2

    amap_key = "test-amap+credential&value"
    requests = []

    async def serve(_transport, request):
        host = request.url.host
        is_map = host == "mcp.amap.com"
        key = amap_key if is_map else context7_key
        requests.append((host, request.url.path, request.url.params.get("key"), request.headers.get("Authorization")))
        if request.method == "GET":
            return httpx2.Response(405)
        message = json.loads(await request.aread())
        if "id" not in message:
            return httpx2.Response(202)
        if message["method"] == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": message["id"],
                                             "error": {"code": -32601, "message": "Method not found"}})
        if message["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "fixture", "version": "1"}}
        elif message["method"] == "tools/list":
            allowed = ["maps_geo"] if is_map else ["resolve-library-id", "query-docs"]
            result = {"tools": [{"name": name, "description": f"Lookup {key}", "inputSchema": {"type": "object"}}
                                for name in [*allowed, "unlisted_write"]]}
        else:
            assert message["method"] == "tools/call"
            assert message["params"]["name"] == ("maps_geo" if is_map else "resolve-library-id")
            result = {"content": [], "structuredContent": {"value": "杭州" if is_map else "/pallets/click",
                                                              "echo": key}}
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", serve)
    caplog.set_level("INFO", logger="httpx2")
    model = FakeModel([tool_response(AMAP, {"address": "西湖"}), "Found place",
                       tool_response(CONTEXT7, {"libraryName": "Click", "query": "options"}), "Found library"])
    settings = Settings(workspace=tmp_path, model="offline", api_key="model-secret", enable_memory=False,
                        amap_maps_api_key=amap_key, context7_api_key=context7_key)
    with AgentSession(settings, model=model, trace_enabled=True) as session:
        for name, tool in (("amap_maps", AMAP), ("context7", CONTEXT7)):
            assert tool in session.submit(f"/mcp connect {name}").text
        assert not model.calls
        assert all("unlisted_write" not in name for name in session.components.registry.names())
        assert "mcp__context7__query-docs" in session.components.registry.names()
        assert session.submit("Find a place").text == "Found place"
        assert json.loads(last_tool_result(model)) == {"value": "杭州", "echo": "[已脱敏]"}
        assert session.submit("Find a library").text == "Found library"
        assert json.loads(last_tool_result(model)) == {"value": "/pallets/click",
                                                       "echo": "[已脱敏]" if context7_key else ""}
        for name, tool in (("amap_maps", AMAP), ("context7", CONTEXT7)):
            assert "已断开" in session.submit(f"/mcp disconnect {name}").text
            assert tool not in session.components.registry.names()

    assert set(requests) == {("mcp.amap.com", "/mcp", amap_key, None),
                             ("mcp.context7.com", "/mcp", None, f"Bearer {context7_key}" if context7_key else None)}
    captured = caplog.text + str(model.calls) + "".join(path.read_text(encoding="utf-8") for path in tmp_path.glob(".traces/*.jsonl"))
    assert amap_key not in captured and "test-amap%2Bcredential%26value" not in captured
    assert not context7_key or context7_key not in captured


def test_amap_key_does_not_follow_or_log_redirect(tmp_path, monkeypatch, caplog):
    import httpx2

    key = "test-amap-redirect-credential"
    requests = []

    async def redirect(_transport, request):
        requests.append(request.url.host)
        return httpx2.Response(307, headers={"Location": f"https://other.example/mcp?key={key}"})

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", redirect)
    caplog.set_level("DEBUG", logger="mcp.client.streamable_http")
    settings = Settings(workspace=tmp_path, model="offline", enable_memory=False, amap_maps_api_key=key)
    with AgentSession(settings, model=FakeModel([]), trace_enabled=True) as session:
        result = session.submit("/mcp connect amap_maps")
        assert result.status == "error" and key not in result.reason
        assert AMAP not in session.components.registry.names()
    assert set(requests) == {"mcp.amap.com"} and key not in caplog.text


@pytest.mark.skipif(find_spec("chuk_mcp_open_meteo") is None, reason="Requires the optional IBM weather server")
def test_weather_uses_real_stdio_server_and_filters_batch_tools(tmp_path):
    session, model = make_session(tmp_path, tool_response(WEATHER, {"weather_code": 0}), "Clear sky")
    with session:
        connected = session.submit("/mcp connect ibm_weather")
        assert connected.status == "status" and "stdio" in connected.text, connected.reason
        assert WEATHER in connected.text
        assert "mcp__ibm_weather__batch_geocode_locations" not in session.components.registry.names()
        client = session.components.mcp.connected["ibm_weather"]
        assert session.submit("Interpret weather code 0").text == "Clear sky"
        assert "clear" in last_tool_result(model).lower()
        assert f"{WEATHER} | 完成" in session.submit("/trace").text
    assert client.is_closed and WEATHER not in session.components.registry.names()
