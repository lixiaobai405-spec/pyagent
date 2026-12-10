"""MiMo 联网插件的计量与人民币单价快照，独立于模型 token。"""

from decimal import Decimal

from ...core.models import block_value
from .normalization import count
from .pricing import is_mimo_endpoint


def plugin_cost(response, base_url, model, expected=False):
    raw = block_value(block_value(response, "usage"), "web_search_usage")
    if raw is None and not expected:
        return None, None, None
    usage = {"tool_usage": count(raw, "tool_usage"), "page_usage": count(raw, "page_usage")}
    price = None
    amount = None
    if is_mimo_endpoint(base_url):
        price = {"currency": "CNY", "per_calls": 1000, "amount": "16",
                 "unit": "tool_usage", "version": "xiaomi-cn-web-2026-10-20",
                 "source": "https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/text-generation/tool-calling/web-search"}
        if usage["tool_usage"] is not None:
            amount = str(Decimal(usage["tool_usage"]) * Decimal(price["amount"]) / price["per_calls"])
    return usage, price, amount
