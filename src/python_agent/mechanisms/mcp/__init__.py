"""适配进程内教学示例与手动连接的 MCP 服务。"""

from .adapter import MCPManager
from .client import MCPClient

__all__ = ["MCPManager", "MCPClient"]
