"""独立搜索服务按额度计量；不虚构模型 token，也不混合币种。"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
import time
from uuid import uuid4

from ...core.models import block_value
from .models import TokenUsage


def reported_credits(response):
    value = block_value(block_value(response, "usage"), "credits")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        credits = Decimal(str(value))
    except InvalidOperation:
        return None
    return str(credits) if credits.is_finite() and credits >= 0 else None


def record_service_request(recorder, call, provider, usd_per_credit=None):
    started, clock = datetime.now(timezone.utc).isoformat(), time.perf_counter()
    response, error = None, None
    try:
        with recorder.observe_request("service", provider):
            response = call()
        return response
    except BaseException as exc:
        error = type(exc).__name__
        raise
    finally:
        try:
            credits = reported_credits(response)
            price, amount = None, None
            if usd_per_credit is not None:
                rate = Decimal(usd_per_credit)
                if not rate.is_finite() or rate <= 0:
                    raise ValueError("额度单价必须为有限正数")
                price = {"currency": "USD", "unit": "credit", "amount": str(rate),
                         "source": "user_config", "version": "configured-2026-11-03"}
                if credits is not None:
                    amount = str(Decimal(credits) * rate)
            remote_id = block_value(response, "request_id")
            if not isinstance(remote_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", remote_id):
                remote_id = None
            recorder._write({"schema_version": 3, "record_type": "service", "provider": provider,
                "request_id": uuid4().hex, "provider_request_id": remote_id,
                "session_id": recorder.session_id, "turn_id": recorder.context.get().get("turn_id"),
                "purpose": recorder.context.get().get("purpose", "unclassified"),
                "started_at": started, "duration_ms": round((time.perf_counter() - clock) * 1000, 3),
                "status": "error" if error else "completed", "error_type": error,
                "protocol": "https", "model": None, "usage": TokenUsage().as_dict(),
                "service_usage": {"credits": credits, "source": "reported" if credits is not None else "unknown"},
                "currency": "USD", "service_price": price, "estimated_cost": amount})
        except Exception:
            recorder._write_failure()


def service_report(records, details=False):
    if not records:
        return []
    known_usage = [r for r in records if r["service_usage"].get("credits") is not None]
    credits = sum((Decimal(r["service_usage"]["credits"]) for r in known_usage), Decimal(0))
    known_cost = [r for r in records if r.get("estimated_cost") is not None]
    dollars = sum((Decimal(r["estimated_cost"]) for r in known_cost), Decimal(0))
    lines = [f"Tavily：请求 {len(records)} 次 | 已报告 {credits} credits | 额度未知 {len(records) - len(known_usage)} 次",
             f"Tavily 已知部分估算：{dollars:.8f} USD | 美元费用未知 {len(records) - len(known_cost)} 次",
             "credits表示服务额度消耗；美元仅按配置单价估算，不代表实际扣款，不与CNY相加。"]
    if details:
        lines.append("时间 | 搜索服务 | credits | 预估 USD | 状态 | 本地请求ID | 服务商请求ID")
        for r in records:
            lines.append(f"{r['started_at']} | {r['provider']} | {r['service_usage'].get('credits')} | "
                         f"{r.get('estimated_cost')} | {r['status']} | {r['request_id']} | {r.get('provider_request_id')}")
    return lines
