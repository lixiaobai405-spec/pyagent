"""离线演示提示词评估器、继续决策、事件恢复与目标完成。"""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel
from python_agent.mechanisms.goals import GoalController, PromptGoalEvaluator


async def demo(directory):
    model = FakeModel([
        '{"ok": false, "reason": "No test result yet", "impossible": false}',
        '{"ok": true, "reason": "Tool result confirms exit code 0", "impossible": false}',
    ])
    evaluator = PromptGoalEvaluator(model)
    controller = GoalController(evaluator)
    controller.set_goal("Tests exit with code 0")
    messages = [{"role": "assistant", "content": "I will run tests."}]
    decision = await controller.evaluate_after_turn(messages)
    assert decision.action == "block"
    print("First decision:", decision)
    events = Path(directory) / "goal-events.json"
    events.write_text(json.dumps(controller.events), encoding="utf-8")
    restored = GoalController.restore(evaluator, json.loads(events.read_text(encoding="utf-8")))
    messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": "test-1", "content": "pytest: 5 passed; exit code 0"}]})
    decision = await restored.evaluate_after_turn(messages)
    assert decision.action == "achieved"
    assert controller.active is not None  # Each controller owns its own state.
    print("Restored decision:", decision)
    print(restored.status())


def main():
    with TemporaryDirectory(prefix="python-agent-goals-") as directory:
        asyncio.run(demo(directory))


if __name__ == "__main__":
    main()
