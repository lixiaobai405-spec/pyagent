"""稳定的公开会话入口；实际实现位于 core/session.py。"""

from .bootstrap import create_components
from .core.session import AgentSession as CoreSession
from .core.models import TurnResult


class AgentSession(CoreSession):
    def __init__(self, settings, *, client=None, model=None, evaluator=None):
        super().__init__(create_components(settings, client=client, model=model, evaluator=evaluator))


__all__ = ("AgentSession", "TurnResult")
