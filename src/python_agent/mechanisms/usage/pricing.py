"""人民币按量价格；只对官方 MiMo 主机应用，历史记录保存价格快照。"""

from decimal import Decimal
from urllib.parse import urlsplit

PRICE_VERSION = "xiaomi-cn-realtime-2026-10-21"
SOURCE = "https://mimo.mi.com/docs/en-US/price/pay-as-you-go"
MIMO_PRICES = {
    "mimo-v2.6-flash": ("1.00", "0.02", "2.00"),
    "mimo-v2.6-pro": ("3.00", "0.025", "6.00"),
    "mimo-v2.6-pro-ultraspeed": ("30.00", "0.25", "60.00"),
}


def is_mimo_endpoint(base_url):
    try:
        url = urlsplit(base_url or "")
        return (url.scheme == "https" and url.hostname == "api.xiaomimimo.com"
                and url.port in (None, 443) and url.username is None and url.password is None)
    except ValueError:
        return False


def price_for(base_url, model):
    if not is_mimo_endpoint(base_url):
        return None
    rates = MIMO_PRICES.get(model)
    if rates is None:
        return None
    return dict(zip(("input", "cached_input", "output"), rates),
                currency="CNY", per_tokens=1000000, version=PRICE_VERSION, source=SOURCE)


def estimate_cost(usage, price):
    if price is None or None in (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens):
        return None
    if usage.cached_input_tokens > usage.input_tokens:
        return None
    if usage.cache_write_tokens not in (None, 0):
        # MiMo 文档未定义 Anthropic 缓存创建字段的收费语义，不猜测。
        return None
    # 推理数是 output 的子集；缓存写入已包含在 input 总数中。
    fresh = usage.input_tokens - usage.cached_input_tokens
    amount = (Decimal(fresh) * Decimal(price["input"])
              + Decimal(usage.cached_input_tokens) * Decimal(price["cached_input"])
              + Decimal(usage.output_tokens) * Decimal(price["output"])) / Decimal(price["per_tokens"])
    return str(amount)
