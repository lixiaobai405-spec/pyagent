import asyncio
import json

import pytest

from python_agent.core.models import ModelResponse
from python_agent.mechanisms.goals import GoalController, GoalError, GoalEvaluation, PromptGoalEvaluator, transcript_text


class Evaluator:
    def __init__(self, *values):
        self.values = iter(values)

    async def evaluate(self, condition, messages):
        value = next(self.values)
        if isinstance(value, Exception):
            raise value
        return value


def test_block_limit_reset_success_and_independent_instances():
    a = GoalController(Evaluator(GoalEvaluation(False, "missing"), GoalEvaluation(False, "missing"), GoalEvaluation(True, "verified")), block_cap=1)
    b = GoalController(Evaluator())
    a.set_goal("tests pass", tokens_at_start=10)
    assert b.active is None
    assert asyncio.run(a.evaluate_after_turn([], background_running=True)).action == "defer"
    assert a.active.iterations == 0
    assert asyncio.run(a.evaluate_after_turn([])).action == "block"
    assert asyncio.run(a.evaluate_after_turn([])).action == "limit"
    assert a.active is not None
    a.begin_query()
    assert a.consecutive_blocks == 0
    assert asyncio.run(a.evaluate_after_turn([])).action == "achieved"
    assert a.active is None
    assert "verified" in a.status()
    assert asyncio.run(b.evaluate_after_turn([])).action == "allow"


def test_error_keeps_goal_active_and_impossible_fails():
    c = GoalController(Evaluator(RuntimeError("offline"), GoalEvaluation(False, "cannot access", impossible=True)))
    c.set_goal("finish")
    decision = asyncio.run(c.evaluate_after_turn([]))
    assert decision.action == "error" and "offline" in decision.reason
    assert c.active.iterations == 0
    assert asyncio.run(c.evaluate_after_turn([])).action == "failed"
    assert c.active is None
    assert "failed" in c.status()


def test_restore_clear_replace_and_validation():
    c = GoalController(Evaluator())
    c.set_goal("first")
    c.set_goal("second")
    restored = GoalController.restore(Evaluator(), c.events)
    assert restored.active.condition == "second"
    assert restored.events is not c.events
    assert restored.clear() == "Goal cleared: second"
    assert restored.clear() == "No goal set"
    assert c.active is not None
    assert GoalController.restore(Evaluator(), restored.events).active is None
    with pytest.raises(GoalError):
        c.set_goal(" ")
    with pytest.raises(GoalError):
        c.set_goal("a" * 4001)
    with pytest.raises(GoalError):
        GoalController(Evaluator(), block_cap=0)


@pytest.mark.parametrize("value", [{"ok": "yes", "reason": "done"}, {"ok": True, "reason": "done", "impossible": True}, {"ok": False, "reason": ""}, []])
def test_prompt_evaluator_rejects_invalid_contract(value):
    class Fake:
        def complete(self, messages, **kwargs):
            return ModelResponse([{"type": "text", "text": json.dumps(value)}])

    with pytest.raises(GoalError):
        asyncio.run(PromptGoalEvaluator(Fake()).evaluate("done", []))


def test_prompt_evaluator_uses_model_contract_and_tool_evidence():
    class Fake:
        def complete(self, messages, **kwargs):
            assert kwargs["model"] == "test-model"
            assert "no tools" in kwargs["system"]
            assert "[tool_result passed]" in messages[0]["content"]
            return ModelResponse([{"type": "text", "text": '```json\n{"ok": true, "reason": "tests passed"}\n```'}])

    result = asyncio.run(PromptGoalEvaluator(Fake(), "test-model").evaluate("tests pass", [{"role": "user", "content": [{"type": "tool_result", "content": "passed"}]}]))
    assert result == GoalEvaluation(True, "tests passed")


def test_transcript_keeps_recent_complete_messages_and_trims_large_newest():
    assert "OLD" not in transcript_text([{"role": "user", "content": "OLD" * 20}, {"role": "user", "content": "NEW"}], 30)
    result = transcript_text([{"role": "user", "content": "a" * 1000}], 100)
    assert len(result) <= 100 and "middle omitted" in result
