# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
from dataclasses import dataclass

DEFAULT_EVALUATOR_MAX_TOKENS = 512
DEFAULT_STOP_HOOK_BLOCK_CAP = 8
MAX_GOAL_LENGTH = 4000

class GoalError(Exception):
    """The goal command or evaluator could not be used safely."""

@dataclass
class GoalState:
    condition: str
    iterations: int
    set_at: float
    tokens_at_start: int
    last_reason: str | None = None

@dataclass(frozen=True)
class GoalEvaluation:
    ok: bool
    reason: str
    impossible: bool = False

@dataclass(frozen=True)
class StopDecision:
    action: str
    reason: str = ""

@dataclass(frozen=True)
class SessionResult:
    text: str
    status: str
    reason: str = ""
