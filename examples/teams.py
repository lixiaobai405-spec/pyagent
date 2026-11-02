"""脚本化离线模型驱动正式团队组件，不需要 API key。"""
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.core.models import ModelResponse
from python_agent.mechanisms.tasks import TaskService, TaskStore
from python_agent.mechanisms.teams import TeamService
from python_agent.mechanisms.worktrees import WorktreeService
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry
from python_agent.mechanisms.hooks import HookRegistry


class OfflineModel:
    def __init__(self, task_id):
        self.task_id = task_id
        self.turn = 0

    def complete(self, messages, **kwargs):
        self.turn += 1
        if self.turn == 1:
            return ModelResponse([{"type": "tool_use", "id": "plan", "name": "submit_plan", "input": {"plan": "检查任务描述，然后标记任务完成。"}}], "tool_use")
        if self.turn == 3:
            return ModelResponse([{"type": "tool_use", "id": "complete", "name": "complete_task", "input": {"task_id": self.task_id}}], "tool_use")
        return ModelResponse([{"type": "text", "text": "等待审批。" if self.turn == 2 else "任务完成。"}])


def main():
    with TemporaryDirectory(prefix="agent-teams-") as directory:
        root = Path(directory)
        tasks = TaskService(TaskStore(root))
        task = tasks.create_task("离线审批演示")
        team = TeamService(root, tasks, WorktreeService(root, tasks), OfflineModel(task.id),
                           base_tools_factory=lambda cwd: [],
                           executor_factory=lambda tools: ToolExecutor(ToolRegistry(tools), HookRegistry()))
        try:
            print(team.spawn_teammate("reader", "helper", "完成演示", task.id, require_plan=True))
            deadline = time.monotonic() + 5
            shutdown_sent = False
            while time.monotonic() < deadline:
                for event in team.drain_events():
                    print(f"[{event['type']}] {event['from']}: {event['content']}")
                    if event["type"] == "plan_approval_request":
                        print(team.review_plan(event["metadata"]["request_id"], True, "批准执行"))
                if tasks.load_task(task.id).status == "completed" and not shutdown_sent:
                    print(team.request_shutdown("reader"))
                    shutdown_sent = True
                if shutdown_sent and not team.active:
                    print("队友已退出；任务状态：", tasks.load_task(task.id).status)
                    break
                threading.Event().wait(0.02)
            else:
                raise RuntimeError("离线演示未在预期时间内结束")
        finally:
            team.close()


if __name__ == "__main__":
    main()
