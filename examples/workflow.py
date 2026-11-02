"""离线演示可信工作流、journal 缓存以及新实例恢复。"""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.mechanisms.workflow import MockAgentRunner, WorkflowRuntime
from python_agent.mechanisms.workflow.samples import DEMO_CHANGES


async def demo(directory):
    runtime = WorkflowRuntime(Path(directory), runner_factory=MockAgentRunner)
    first = await runtime.run_workflow("review-changes", {"changes": DEMO_CHANGES})
    assert first["task"]["status"] == "completed"
    run_id = first["launched"]["runId"]
    restored = WorkflowRuntime(Path(directory), runner_factory=MockAgentRunner)
    assert restored.read_last_run() == run_id
    resumed = await restored.run_workflow("review-changes", resume_from_run_id=run_id)
    assert resumed["result"] == first["result"]
    assert resumed["task"]["usage"] == {"agents": 0, "tokens": 0}
    print(json.dumps({"result": resumed["result"], "initial_usage": first["task"]["usage"], "resumed_usage": resumed["task"]["usage"]}, indent=2))


def main():
    with TemporaryDirectory(prefix="python-agent-workflow-") as directory:
        asyncio.run(demo(directory))


if __name__ == "__main__":
    main()
