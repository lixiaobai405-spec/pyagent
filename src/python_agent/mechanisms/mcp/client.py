"""MCP 工具发现/调用边界；不把服务端描述当成宿主授权。"""


class MCPClient:
    def __init__(self, name, tools=(), handlers=None):
        self.name = name
        self.tools = list(tools)
        self.handlers = handlers or {}

    def call_tool(self, name, arguments):
        handler = self.handlers.get(name)
        if handler is None:
            return f"Unknown MCP tool: {name}"
        return str(handler(**arguments))
