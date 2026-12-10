"""网页工具的统一结果；服务商字段不穿透到主循环。"""

from dataclasses import dataclass, field, asdict


@dataclass(frozen=True)
class SearchSource:
    title: str
    url: str
    snippet: str = ""
    published_at: str | None = None


@dataclass(frozen=True)
class SearchResult:
    provider: str
    query: str
    summary: str
    sources: list[SearchSource] = field(default_factory=list)
    truncated: bool = False
    warning: str = ""

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class FetchResult:
    url: str
    title: str
    text: str
    content_type: str
    truncated: bool = False

    def as_dict(self):
        return asdict(self)
