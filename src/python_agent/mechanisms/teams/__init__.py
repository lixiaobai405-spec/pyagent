"""线程队友、邮箱及协议的公开入口。"""
from .mailbox import MessageBus, is_valid_agent_name
from .protocols import ProtocolRegistry, ProtocolState
from .service import TeamService

__all__ = ["MessageBus", "ProtocolRegistry", "ProtocolState", "TeamService", "is_valid_agent_name"]
