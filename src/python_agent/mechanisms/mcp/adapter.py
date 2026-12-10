"""动态工具池适配：命名空间、schema、冲突检查与宿主权限。"""

from importlib.util import find_spec
from pathlib import Path
import re
import sys
import threading

from ...tools.base import Tool, object_schema
from .docs import DOC_RESULT_KEYS, is_link, is_public_doc_name, normalize_docs_directory
from .http import StreamableHTTPMCPClient
from .mock_servers import docs_server, deploy_server
from .sdk import MCPConnectionError, format_external_result
from .stdio import StdioMCPClient


def normalize_name(name):
    result = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    if not result:
        raise ValueError("Empty MCP name")
    return result


def bind_handler(client, tool_name):
    # 固定路由保存在闭包中，不能被模型参数覆盖。
    def invoke(**kwargs):
        return client.call_tool(tool_name, kwargs)
    return invoke


class MCPManager:
    READ_ONLY = frozenset({("docs", "search"), ("docs", "get_version"), ("deploy", "status")})
    LOCAL_NAME = "docs_local"
    WEATHER_NAME = "ibm_weather"
    LEARN_NAME = "microsoft_learn"
    AMAP_NAME = "amap_maps"
    CONTEXT7_NAME = "context7"
    MANUAL_TOOLS = {
        LOCAL_NAME: frozenset(DOC_RESULT_KEYS),
        WEATHER_NAME: frozenset({"geocode_location", "get_weather_forecast", "get_air_quality",
                                "get_historical_weather", "get_marine_forecast", "interpret_weather_code"}),
        LEARN_NAME: frozenset({"microsoft_docs_search", "microsoft_docs_fetch", "microsoft_code_sample_search"}),
        AMAP_NAME: frozenset({"maps_geo", "maps_regeocode", "maps_ip_location", "maps_weather",
                              "maps_bicycling", "maps_direction_walking", "maps_direction_driving",
                              "maps_direction_transit_integrated", "maps_distance", "maps_text_search",
                              "maps_around_search", "maps_search_detail"}),
        CONTEXT7_NAME: frozenset({"resolve-library-id", "query-docs"}),
    }
    MANUAL_TRANSPORTS = {LOCAL_NAME: "stdio", WEATHER_NAME: "stdio", LEARN_NAME: "Streamable HTTP",
                         AMAP_NAME: "Streamable HTTP", CONTEXT7_NAME: "Streamable HTTP"}

    def __init__(self, registry, permissions, factories=None, *, workspace=None, local_factory=None,
                 amap_key="", context7_key=""):
        self.registry, self.permissions = registry, permissions
        self.factories = factories if factories is not None else {"docs": docs_server, "deploy": deploy_server}
        self.connected = {}
        self.workspace = workspace
        self.local_factory = local_factory or self._launch_docs
        self.external_factories = {
            self.WEATHER_NAME: self._launch_weather,
            self.LEARN_NAME: lambda: StreamableHTTPMCPClient("https://learn.microsoft.com/api/mcp"),
            self.AMAP_NAME: lambda: self._launch_amap(amap_key),
            self.CONTEXT7_NAME: lambda: StreamableHTTPMCPClient("https://mcp.context7.com/mcp",
                                                               api_key=context7_key),
        }
        self._manual_tool_names = {}
        self._connected_docs_directory = None
        self._lock = threading.RLock()
        self._closed = False

    def connect(self, name):
        with self._lock:
            if name not in self.factories or name in self.MANUAL_TOOLS:
                return f"Unknown server '{name}'. Available: {', '.join(self.factories)}"
            if name in self.connected:
                return f"MCP server '{name}' already connected"
            return self._register(name, self.factories[name]())

    def _register(self, name, client, *, manual=False):
        previous = self._manual_tool_names.get(name, ())
        additions, policies = [], {}
        names = set(self.registry.names()).difference(previous)
        for definition in client.tools:
            raw_name = definition["name"]
            if manual and raw_name not in self.MANUAL_TOOLS[name]:
                continue
            full_name = f"mcp__{normalize_name(name)}__{normalize_name(raw_name)}"
            if len(full_name) > 64 or full_name in names:
                raise ValueError(f"MCP tool name collision or invalid length: {full_name}")
            schema = definition.get("inputSchema", {})
            if not isinstance(schema, dict) or schema.get("type", "object") != "object":
                raise ValueError("MCP tool schema must be an object")
            names.add(full_name)
            handler = self._manual_handler(name, client, raw_name) if manual else bind_handler(client, raw_name)
            additions.append(Tool(full_name, definition.get("description", ""), schema, handler))
            policies[full_name] = "allow" if manual or (name, raw_name) in self.READ_ONLY else "confirm"
        if manual and not additions:
            raise MCPConnectionError(f"{name} 没有公布宿主允许的工具。")
        self._remove_manual_tools(name)
        try:
            self.registry.register_many(additions)
            self.permissions.mcp_policies.update(policies)
            self.connected[name] = client
            if manual:
                self._manual_tool_names[name] = tuple(policies)
        except BaseException:
            if manual:
                self._manual_tool_names.pop(name, None)
                for tool in additions:
                    if self.registry.get(tool.name) is tool:
                        self.registry.unregister(tool.name)
                        self.permissions.mcp_policies.pop(tool.name, None)
            raise
        return f"Connected to MCP server '{name}'. Discovered {len(additions)} tools: {', '.join(t.name for t in additions)}"

    @staticmethod
    def _launch_docs(directory):
        return StdioMCPClient(sys.executable, ["-I", "-m", "python_agent.mechanisms.mcp.docs_server", str(directory)],
                              directory)

    @staticmethod
    def _launch_weather():
        if find_spec("chuk_mcp_open_meteo") is None:
            raise MCPConnectionError("缺少 IBM 天气服务，请运行 uv sync --locked --extra mcp-weather --extra dev。")
        # IBM's stdio server writes through Python's text streams, which can default to a Windows code page.
        return StdioMCPClient(sys.executable, ["-I", "-X", "utf8", "-m",
                                              "python_agent.mechanisms.mcp.weather_server"],
                              Path(sys.prefix), connect_timeout=12, call_timeout=18,
                              result_formatter=format_external_result)

    @staticmethod
    def _launch_amap(api_key):
        if not api_key:
            raise MCPConnectionError("高德地图需要 AMAP_MAPS_API_KEY，请本地配置高德 Web 服务 Key 后重启 Agent。")
        return StreamableHTTPMCPClient("https://mcp.amap.com/mcp", api_key=api_key, key_in_query=True)

    def _docs_directory(self, directory):
        if self.workspace is None:
            raise ValueError("文档目录必须是工作区内的相对路径。")
        directory = normalize_docs_directory(directory)
        try:
            candidate = self.workspace.root
            for part in Path(directory).parts:
                candidate /= part
                if is_link(candidate):
                    raise ValueError("文档目录不能经过符号链接或目录连接。")
            root = self.workspace.resolve(directory)
            excluded = self.workspace.excluded_root
            if excluded is not None and excluded.is_relative_to(root):
                if all(is_public_doc_name(part) for part in excluded.relative_to(root).parts):
                    raise ValueError("文档目录不能包含用户数据目录。")
            if not root.is_dir():
                raise ValueError("文档目录不存在或不是目录。")
            return root
        except (OSError, RuntimeError):
            raise ValueError("无法访问文档目录。") from None

    def connect_local(self, directory="docs"):
        return self._connect_manual(self.LOCAL_NAME, self.local_factory, directory=directory)

    def connect_manual(self, name, directory=None):
        if name == self.LOCAL_NAME:
            return self.connect_local("docs" if directory is None else directory)
        if directory is not None or name not in self.external_factories:
            raise ValueError("外部 MCP 服务只接受服务名称。")
        return self._connect_manual(name, self.external_factories[name])

    def connect_saved(self, name, directory=None):
        if name != self.LOCAL_NAME:
            return self.connect_manual(name, directory)
        return self._connect_manual(self.LOCAL_NAME, self.local_factory,
                                    directory="docs" if directory is None else directory, match_directory=True)

    def _connect_manual(self, name, factory, *, directory=None, match_directory=False):
        with self._lock:
            if self._closed:
                raise MCPConnectionError(f"会话已关闭，无法连接 {name}。")
            current = self.connected.get(name)
            if current is not None:
                if self._is_active_manual(name):
                    if name == self.LOCAL_NAME:
                        if not match_directory:
                            return "docs_local 已连接。切换目录前请先断开。"
                        if self._docs_directory(directory) != self._connected_docs_directory:
                            raise MCPConnectionError("当前连接使用其他文档目录。请先执行 /mcp disconnect docs_local。")
                    return self._service_status(name)
                self.disconnect_manual(name)
            docs_directory = self._docs_directory(directory) if name == self.LOCAL_NAME else None
            client = factory(docs_directory) if docs_directory is not None else factory()
            try:
                client.start()
                if not client.is_open:
                    raise MCPConnectionError(f"{name} 在连接完成前退出。")
                self._register(name, client, manual=True)
                if docs_directory is not None:
                    self._connected_docs_directory = docs_directory
                return self._service_status(name)
            except BaseException:
                self._remove_manual_tools(name)
                try:
                    client.close()
                except MCPConnectionError:
                    # Retry cleanup on the next disconnect or session exit.
                    self.connected[name] = client
                else:
                    self.connected.pop(name, None)
                raise

    def _manual_handler(self, name, client, tool_name):
        def invoke(**arguments):
            try:
                return client.call_tool(tool_name, arguments)
            finally:
                if not client.is_open:
                    with self._lock:
                        if self.connected.get(name) is client:
                            self._prune_service(name, client)
        return invoke

    def _remove_manual_tools(self, name):
        for tool_name in self._manual_tool_names.pop(name, ()):
            self.registry.unregister(tool_name)
            self.permissions.mcp_policies.pop(tool_name, None)

    def disconnect_local(self):
        return self.disconnect_manual(self.LOCAL_NAME)

    def disconnect_manual(self, name):
        if name not in self.MANUAL_TOOLS:
            raise ValueError("未知的 MCP 服务。")
        with self._lock:
            client = self.connected.get(name)
            if client is None:
                return f"{name} 未连接。"
            self._remove_manual_tools(name)
            client.close()
            self.connected.pop(name)
            if name == self.LOCAL_NAME:
                self._connected_docs_directory = None
            return f"{name} 已断开。"

    def close(self):
        with self._lock:
            self._closed = True
            failed = []
            for name in self.MANUAL_TOOLS:
                try:
                    self.disconnect_manual(name)
                except MCPConnectionError:
                    failed.append(name)
            if failed:
                raise MCPConnectionError(f"MCP 连接关闭超时：{', '.join(failed)}。")

    def _prune_service(self, name, client):
        if not client.is_open:
            self._remove_manual_tools(name)
            if client.is_closed:
                self.connected.pop(name)
            return
        if client.tools_changed.is_set():
            try:
                client.refresh()
                self._register(name, client, manual=True)
            except (TimeoutError, ValueError, MCPConnectionError):
                self._remove_manual_tools(name)
                if client.is_open:
                    try:
                        client.close()
                    except MCPConnectionError:
                        pass  # Keep the closing client tracked for the next disconnect or session exit.
                if client.is_closed:
                    self.connected.pop(name)

    def refresh_services(self):
        """Remove disconnected tools and update changed definitions before building a model request."""
        with self._lock:
            for name in self.MANUAL_TOOLS:
                if name in self._manual_tool_names:
                    self._prune_service(name, self.connected[name])

    def _is_active_manual(self, name):
        return name in self._manual_tool_names and self.connected[name].is_open

    def active_names(self):
        with self._lock:
            return [name for name in self.connected if name not in self.MANUAL_TOOLS or self._is_active_manual(name)]

    def _service_status(self, name):
        transport = self.MANUAL_TRANSPORTS[name]
        if self._is_active_manual(name):
            client = self.connected[name]
            names = ", ".join(self._manual_tool_names[name])
            return f"{name} 已连接 · {transport} · MCP {client.protocol_version} · 可用工具 {names}"
        directory = " [目录]" if name == self.LOCAL_NAME else ""
        return f"{name} 未连接 · {transport} · 使用 /mcp connect {name}{directory}"

    def local_status(self):
        with self._lock:
            self.refresh_services()
            return self._service_status(self.LOCAL_NAME)

    def status(self):
        with self._lock:
            self.refresh_services()
            return "\n".join(self._service_status(name) for name in self.MANUAL_TOOLS)

    def connected_statuses(self):
        with self._lock:
            self.refresh_services()
            return [self._service_status(name) for name in self.MANUAL_TOOLS if self._is_active_manual(name)]

    def tools(self):
        return [Tool("connect_mcp", "Connect an in-process DEMO MCP server.", object_schema({"name": {"type": "string"}}, ["name"]), self.connect)]
