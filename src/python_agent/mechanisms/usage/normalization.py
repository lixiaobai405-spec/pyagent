"""隔离三种 API 的计量语义；统一 input_tokens 包含全部缓存输入。"""

from ...core.models import block_value as value
from .models import TokenUsage


def count(obj, key, default=None):
    item = value(obj, key, default)
    return item if isinstance(item, int) and not isinstance(item, bool) and item >= 0 else None


def normalize_usage(response, protocol):
    usage = value(response, "usage")
    if usage is None:
        return TokenUsage()
    if protocol == "anthropic":
        fresh = count(usage, "input_tokens")
        # Anthropic SDK 将缺失的可选缓存字段表示为 None，等同未使用缓存。
        read = count(usage, "cache_read_input_tokens") if value(usage, "cache_read_input_tokens") is not None else 0
        write = count(usage, "cache_creation_input_tokens") if value(usage, "cache_creation_input_tokens") is not None else 0
        total = fresh + read + write if None not in (fresh, read, write) else None
        return TokenUsage(total, read, write, count(usage, "output_tokens"),
                          count(value(usage, "output_tokens_details"), "thinking_tokens"))
    chat = protocol == "openai"
    details = value(usage, "prompt_tokens_details" if chat else "input_tokens_details")
    output_details = value(usage, "completion_tokens_details" if chat else "output_tokens_details")
    return TokenUsage(count(usage, "prompt_tokens" if chat else "input_tokens"),
                      count(details, "cached_tokens"), 0,
                      count(usage, "completion_tokens" if chat else "output_tokens"),
                      count(output_details, "reasoning_tokens"))
