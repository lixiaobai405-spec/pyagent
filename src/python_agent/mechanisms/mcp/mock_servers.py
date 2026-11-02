"""固定示例数据，调用这些服务不会检索真实文档或部署应用。"""

from .client import MCPClient


def docs_server():
    return MCPClient("docs", [
        {"name": "search", "description": "DEMO: search simulated documentation.", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
        {"name": "get_version", "description": "DEMO: get a simulated API version.", "inputSchema": {"type": "object", "properties": {}}},
    ], {"search": lambda query: f"[docs] Found 3 results for '{query}'", "get_version": lambda: "[docs] API v2.1.0"})


def deploy_server():
    schema = {"type": "object", "properties": {"service": {"type": "string"}}, "required": ["service"]}
    return MCPClient("deploy", [
        {"name": "trigger", "description": "DEMO: simulate a deployment.", "inputSchema": schema},
        {"name": "status", "description": "DEMO: simulate deployment status.", "inputSchema": schema},
    ], {"trigger": lambda service: f"[deploy] Triggered: {service}", "status": lambda service: f"[deploy] {service}: running (v1.4.2)"})
