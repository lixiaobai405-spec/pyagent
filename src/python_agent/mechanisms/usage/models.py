"""用量以 token 整数表示；None 表示服务端未报告，不能等同于零。"""

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_write_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None

    def as_dict(self):
        return asdict(self)
