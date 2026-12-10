"""持久队友循环；用注入的模型、工作工具和执行器组合运行。"""
import threading
from contextvars import copy_context
from pathlib import Path

from .mailbox import MessageBus, is_valid_agent_name
from .protocols import (ProtocolRegistry, submit_plan, request_plan, review_plan,
                        apply_plan_response, request_shutdown)
from .models import TeamState
from .teammate import execute_tool, run_teammate
from .tools import build_tools


class TeamService:
    def __init__(self, root: Path, tasks, worktrees, model, base_tools_factory,
                 executor_factory, stop_event=None, max_turns=40, *, skills=None):
        self.root = Path(root).resolve()
        self.tasks, self.worktrees, self.model = tasks, worktrees, model
        self.base_tools_factory, self.executor_factory = base_tools_factory, executor_factory
        self.skills = skills
        self.stop_event = stop_event if stop_event is not None else threading.Event()
        self.max_turns = max_turns
        self.bus = MessageBus(self.root)
        self.protocols = ProtocolRegistry()
        self.state = TeamState()
        self.active = self.state.active
        self.plan_gates = self.state.plan_gates
        self.plan_request_ids = self.state.plan_request_ids
        self.threads = self.state.threads
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._dispatch_paused = False
        self._previous_guard = tasks.completion_guard
        self._previous_changed = tasks.assignment_changed
        tasks.completion_guard = self._completion_guard
        tasks.assignment_changed = self._assignment_changed

    def _completion_guard(self, owner):
        previous = self._previous_guard(owner)
        if previous:
            return previous
        gate = self.plan_gates.get(owner, "not_required")
        return f"plan status is {gate}" if gate not in {"not_required", "approved"} else None

    def _assignment_changed(self, owner):
        self._previous_changed(owner)
        with self._lock:
            if self.plan_gates.get(owner, "not_required") != "not_required":
                self.plan_gates[owner] = "required"
            self.plan_request_ids.pop(owner, None)

    def _stopped(self):
        return self._closed.is_set() or self.stop_event.is_set()

    def _send(self, sender, to, content, msg_type="message", metadata=None):
        with self._lock:
            if self._stopped() or self._dispatch_paused:
                return "Team dispatch is unavailable"
            if to != "lead" and to not in self.active:
                return f"Agent '{to}' is not active"
            self.bus.send(sender, to, content, msg_type, metadata)
        return f"Sent to {to}"

    def send_message(self, to: str, content: str):
        return self._send("lead", to, content)

    def spawn_teammate(self, name: str, role: str, prompt: str, task_id=None, require_plan=False):
        if not is_valid_agent_name(name) or name.casefold() in {"agent", "lead"}:
            return "Invalid teammate name"
        with self._lock:
            if self._stopped():
                return "Team is closed"
            if self._dispatch_paused:
                return "Team dispatch is paused"
            if any(existing.casefold() == name.casefold() for existing in self.active):
                return f"Teammate '{name}' already exists"
            self.active[name] = "working"
            self.plan_gates[name] = "required" if require_plan else "not_required"
        if task_id:
            try:
                claimed = self.tasks.claim_task(task_id, name)
            except (ValueError, FileNotFoundError) as exc:
                claimed = f"Error: {exc}"
            if not claimed.startswith("Claimed "):
                with self._lock:
                    self.active.pop(name, None)
                    self.plan_gates.pop(name, None)
                return f"Cannot spawn teammate '{name}': {claimed}"
        # 保存创建队友时的轮次上下文；后续后台请求归属创建轮次，避免串到新问题。
        context = copy_context()
        thread = threading.Thread(target=context.run,
                                  args=(run_teammate, self, name, role, prompt, task_id, require_plan),
                                  name=f"agent-{name}", daemon=True)
        with self._lock:
            self.threads[name] = thread
        thread.start()
        return f"Teammate '{name}' spawned as {role}"


    def list_teammates(self):
        with self._lock:
            return "\n".join(f"{name}: {status}" for name, status in self.active.items()) or "No active teammates."

    def has_running_work(self):
        with self._lock:
            return any(status in {"working", "stopping"} for status in self.active.values())

    def needs_input(self):
        with self._lock:
            return any(gate == "pending" for gate in self.plan_gates.values())

    def handoff_blocker(self):
        with self._lock:
            if self.needs_input():
                return "还有队友计划等待审批。"
            if any(status != "idle" for status in self.active.values()):
                return "还有队友正在工作。"
            if self.bus.peek("lead") or any(self.bus.peek(name) for name in self.active):
                return "还有未处理的队友消息。"
        return None

    def pause_dispatch(self):
        with self._lock:
            blocker = self.handoff_blocker()
            if blocker is None:
                self._dispatch_paused = True
            return blocker

    def resume_dispatch(self):
        with self._lock:
            self._dispatch_paused = False

    def take_idle_work(self, name):
        with self._lock:
            if self._stopped() or self._dispatch_paused:
                return [], None
            previous = self.active[name]
            self.active[name] = "working"
            inbox = self.bus.read_inbox(name)
            if inbox:
                return inbox, None
            if self.plan_gates.get(name) == "pending":
                self.active[name] = previous
                return [], None
        # Claiming may call back into TeamService from inside the task-store lock.
        task = self.tasks.claim_next_task(name)
        if task is None:
            with self._lock:
                self.active[name] = "idle"
        return [], task

    def drain_events(self):
        messages = self.bus.read_inbox("lead")
        with self._lock:
            for msg in messages:
                if msg.get("type") == "shutdown_response":
                    meta = msg.get("metadata", {})
                    self.protocols.match_response("shutdown_response", meta.get("request_id"), meta.get("approve", False), msg.get("from"), msg.get("to"))
        return messages

    def close(self):
        self._closed.set()
        with self._lock:
            threads = list(self.threads.values())
        for thread in threads:
            thread.join(timeout=2)


    def execute_tool(self, name, executor, call):
        return execute_tool(self, name, executor, call)

    def tools(self):
        return build_tools(self)


    def submit_plan(self, name, plan):
        return submit_plan(self, name, plan)

    def request_plan(self, name, task):
        return request_plan(self, name, task)

    def review_plan(self, request_id, approve, feedback=""):
        return review_plan(self, request_id, approve, feedback)

    def apply_plan_response(self, name, message):
        return apply_plan_response(self, name, message)

    def request_shutdown(self, name):
        return request_shutdown(self, name)
