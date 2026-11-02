"""上下文管理：先保存/裁剪，最后才调用模型摘要。"""

from .compaction import ContextManager

__all__ = ["ContextManager"]
