"""斜杠命令只解释用户输入；任务执行仍交给同一个 AgentLoop。"""

import json

from .core.models import TurnResult
CLEAR_ALIASES = frozenset({"clear", "stop", "off", "reset", "none", "cancel"})


class CommandRouter:
    def __init__(self, goal, tasks, teams, context):
        self.goal, self.tasks, self.teams, self.context = goal, tasks, teams, context

    def handle(self, query, state):
        """返回 (要执行的请求, 可直接显示的结果)，两者只使用一个。"""
        if query == "/goal":
            return None, TurnResult(self.goal.status(state.total_tokens), "status")
        if query.startswith("/goal "):
            condition = query[6:].strip()
            if condition.lower() in CLEAR_ALIASES:
                return None, TurnResult(self.goal.clear(), "cleared")
            self.goal.set_goal(condition, state.total_tokens)
            return condition, None
        if query == "/tasks":
            from dataclasses import asdict
            return None, TurnResult(json.dumps([asdict(task) for task in self.tasks.list_tasks()], ensure_ascii=False, indent=2), "status")
        if query == "/team":
            return None, TurnResult(self.teams.list_teammates(), "status")
        if query == "/compact":
            if state.messages:
                state.messages[:] = self.context.compact(state.messages, state.active_request)
            return None, TurnResult("上下文已压缩。", "status")
        if query == "/help":
            return None, TurnResult("/goal 条件 | /goal | /goal clear | /tasks | /team | /compact | /help | /quit", "status")
        return query, None
