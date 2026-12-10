"""实际请求边界记录；ContextVar 隔离并发调用的用途和轮次。"""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
import time
from uuid import uuid4
import warnings
from decimal import Decimal

from ...core.models import block_value
from ...llm.attachment_input import redact_attachment_payload
from .normalization import normalize_usage
from .pricing import price_for, estimate_cost
from .plugins import plugin_cost
from .services import record_service_request


class UsageRecorder:
    def __init__(self, store, base_url=None):
        self.store, self.base_url = store, base_url
        self.session_id = uuid4().hex
        self.context = ContextVar(f"usage-{self.session_id}", default={})
        self.last_turn_id = None
        self.write_failures = 0
        self.trace = None

    @contextmanager
    def scope(self, **metadata):
        token = self.context.set({**self.context.get(), **metadata})
        try:
            yield
        finally:
            self.context.reset(token)

    @contextmanager
    def turn(self):
        turn_id = uuid4().hex
        self.last_turn_id = turn_id
        with self.scope(turn_id=turn_id):
            yield turn_id

    def request(self, call, protocol, model, *, base_url=None, plugin_expected=False, payload=None):
        started, clock = datetime.now(timezone.utc).isoformat(), time.perf_counter()
        response, error = None, None
        try:
            with self.observe_request("model", model, protocol=protocol, payload=payload):
                response = call()
            return response
        except BaseException as exc:
            error = type(exc).__name__
            raise
        finally:
            try:
                usage = normalize_usage(response, protocol)
                actual_model = block_value(response, "model") or model
                endpoint = base_url if base_url is not None else self.base_url
                price = price_for(endpoint, actual_model)
                model_cost = estimate_cost(usage, price)
                plugin_usage, plugin_price, extra_cost = plugin_cost(response, endpoint, actual_model, plugin_expected)
                total_cost = model_cost
                if plugin_usage is not None:
                    total_cost = (str(Decimal(model_cost) + Decimal(extra_cost))
                                  if model_cost is not None and extra_cost is not None else None)
                status = "error" if error else block_value(response, "status", "completed")
                record = {"schema_version": 2, "request_id": uuid4().hex,
                          "session_id": self.session_id, "turn_id": self.context.get().get("turn_id"),
                          "purpose": self.context.get().get("purpose", "unclassified"),
                          "protocol": protocol, "model": actual_model,
                          "started_at": started, "duration_ms": round((time.perf_counter() - clock) * 1000, 3),
                          "status": status, "error_type": error, "usage": usage.as_dict(),
                          "price": price, "model_estimated_cost": model_cost,
                          "plugin_usage": plugin_usage, "plugin_price": plugin_price,
                          "plugin_estimated_cost": extra_cost, "estimated_cost": total_cost}
                self._write(record)
            except Exception:
                self._write_failure()

    def service_request(self, call, provider, *, usd_per_credit=None):
        return record_service_request(self, call, provider, usd_per_credit)

    def observe_request(self, category, name, *, protocol=None, payload=None):
        if self.trace is None:
            return nullcontext()
        metadata = self.context.get()
        if redactions := metadata.get("attachment_redactions"):
            payload = redact_attachment_payload(payload, redactions)
        return self.trace.request(category, name, metadata.get("purpose", "unclassified"),
                                  protocol=protocol, payload=payload)

    def _write(self, record):
        try:
            self.store.append(record)
        except Exception:
            self._write_failure()

    def _write_failure(self):
        # 账本失败不能重试已完成请求或覆盖原始异常。
        self.write_failures += 1
        try:
            warnings.warn("用量账本写入失败，本次统计可能不完整。", RuntimeWarning)
        except Warning:
            pass


class ScopedModel:
    """绑定调用用途，不改变 ModelClient 接口，也不重复记录 SDK 调用。"""
    def __init__(self, model, recorder, purpose, *, prepare=None, default_model=None):
        self.model, self.recorder, self.purpose = model, recorder, purpose
        self.prepare, self.default_model = prepare, default_model

    def complete(self, messages, *args, **kwargs):
        redactions = ()
        if self.prepare is not None:
            messages, redactions = self.prepare(messages, model=kwargs.get("model") or self.default_model)
        with self.recorder.scope(purpose=self.purpose, attachment_redactions=redactions):
            return self.model.complete(messages, *args, **kwargs)
