"""可复用网页机制；先提供本地工具，以后可包装为 MCP。"""

from .service import WebService
from .tools import build_tools

__all__ = ["WebService", "build_tools"]
