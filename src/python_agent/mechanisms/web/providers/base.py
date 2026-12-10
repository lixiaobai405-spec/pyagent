"""只定义搜索行为，不依赖模型协议或工具执行器。"""

from typing import Protocol
from ..models import SearchResult


class SearchProvider(Protocol):
    def search(self, query: str, max_results: int) -> SearchResult: ...
    def close(self) -> None: ...
