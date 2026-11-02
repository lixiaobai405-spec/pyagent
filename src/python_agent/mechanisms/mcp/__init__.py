"""当前只实现进程内模拟服务；真实 transport 属于后续扩展。"""

from .adapter import MCPManager
from .client import MCPClient

__all__ = ["MCPManager", "MCPClient"]
