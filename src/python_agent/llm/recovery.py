"""可恢复的模型错误：重试状态属于一次执行，不属于全局模块。"""

from dataclasses import dataclass
import random
import time

OVERLOAD_STATUS = {500, 502, 503, 504, 529}
OVERLOAD_NAMES = {"overloadederror", "internalservererror", "serviceunavailableerror"}
CONNECTION_NAMES = {"apiconnectionerror", "apitimeouterror", "connecterror", "readtimeout"}
LONG_CONTEXT_HINTS = ("maximum context length", "reduce the length of the messages",
                      "context_length_exceeded", "max_context_window")


@dataclass
class RecoveryState:
    current_model: str
    has_escalated: bool = False
    recovery_count: int = 0
    consecutive_529: int = 0
    has_attempted_reactive_compact: bool = False


def is_prompt_too_long_error(error):
    message = str(error).lower()
    return (("prompt" in message and "long" in message)
            or any(hint in message for hint in LONG_CONTEXT_HINTS))


def classify(error):
    """返回 (是否可重试, 是否按过载处理)；优先读 status_code，字符串匹配只作兜底。"""
    name = type(error).__name__.lower()
    message = str(error).lower()
    status = getattr(error, "status_code", None)
    status = status if isinstance(status, int) else None
    limited = status == 429 or "ratelimit" in name or "429" in message
    overloaded = (status in OVERLOAD_STATUS or name in OVERLOAD_NAMES
                  or "overloaded" in name or "overloaded" in message or "529" in message)
    connection = name in CONNECTION_NAMES
    return limited or overloaded or connection, overloaded


class RecoveryPolicy:
    def __init__(self, fallback_model=None, max_retries=3, sleep=time.sleep):
        self.fallback_model = fallback_model
        self.max_retries = max_retries
        self.sleep = sleep

    def call(self, operation, state):
        for attempt in range(self.max_retries):
            try:
                response = operation(state.current_model)
                state.consecutive_529 = 0
                return response
            except Exception as exc:
                retryable, overloaded = classify(exc)
                if not retryable:
                    raise
                if overloaded:
                    state.consecutive_529 += 1
                    if state.consecutive_529 >= 2 and self.fallback_model:
                        state.current_model = self.fallback_model
                        state.consecutive_529 = 0
                base = min(0.5 * 2 ** attempt, 32)
                self.sleep(base + random.uniform(0, base * 0.25))
        raise RuntimeError(f"Max retries ({self.max_retries}) exceeded")
