"""动态工具池适配：命名空间、schema、冲突检查与宿主权限。"""

import re
from ...tools.base import Tool, object_schema
from .mock_servers import docs_server, deploy_server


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

    def __init__(self, registry, permissions, factories=None):
        self.registry, self.permissions = registry, permissions
        self.factories = factories if factories is not None else {"docs": docs_server, "deploy": deploy_server}
        self.connected = {}

    def connect(self, name):
        if name in self.connected:
            return f"MCP server '{name}' already connected"
        if name not in self.factories:
            return f"Unknown server '{name}'. Available: {', '.join(self.factories)}"
        client = self.factories[name]()
        additions, policies, names = [], {}, set(self.registry.names())
        for definition in client.tools:
            raw_name = definition["name"]
            full_name = f"mcp__{normalize_name(name)}__{normalize_name(raw_name)}"
            if len(full_name) > 64 or full_name in names:
                raise ValueError(f"MCP tool name collision or invalid length: {full_name}")
            schema = definition.get("inputSchema", {})
            if not isinstance(schema, dict) or schema.get("type", "object") != "object":
                raise ValueError("MCP tool schema must be an object")
            names.add(full_name)
            additions.append(Tool(full_name, definition.get("description", ""), schema, bind_handler(client, raw_name)))
            policies[full_name] = "allow" if (name, raw_name) in self.READ_ONLY else "confirm"
        self.registry.register_many(additions)
        self.permissions.mcp_policies.update(policies)
        self.connected[name] = client
        return f"Connected to MCP server '{name}'. Discovered {len(additions)} tools: {', '.join(t.name for t in additions)}"

    def tools(self):
        return [Tool("connect_mcp", "Connect an in-process DEMO MCP server.", object_schema({"name": {"type": "string"}}, ["name"]), self.connect)]
