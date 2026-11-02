"""可恢复的模型错误：重试状态属于一次执行，不属于全局模块。"""

from dataclasses import dataclass
import random
import time


@dataclass
class RecoveryState:
    current_model: str
    has_escalated: bool = False
    recovery_count: int = 0
    consecutive_529: int = 0
    has_attempted_reactive_compact: bool = False


def is_prompt_too_long_error(error):
    message = str(error).lower()
    return (("prompt" in message and "long" in message) or "context_length_exceeded" in message
            or "max_context_window" in message)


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
                name, message = type(exc).__name__.lower(), str(exc).lower()
                limited = "ratelimit" in name or "429" in message
                overloaded = "overloaded" in name or "529" in message or "overloaded" in message
                if not limited and not overloaded:
                    raise
                if overloaded:
                    state.consecutive_529 += 1
                    if state.consecutive_529 >= 2 and self.fallback_model:
                        state.current_model = self.fallback_model
                        state.consecutive_529 = 0
                base = min(0.5 * 2 ** attempt, 32)
                self.sleep(base + random.uniform(0, base * 0.25))
        raise RuntimeError(f"Max retries ({self.max_retries}) exceeded")
