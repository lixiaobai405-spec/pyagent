"""协议请求绑定身份、方向和任务版本，避免旧审批复用。"""
import secrets
import time
from dataclasses import dataclass, field


@dataclass
class ProtocolState:
    request_id: str
    type: str
    sender: str
    target: str
    status: str
    payload: str
    work_version: int | None = None
    task_id: str | None = None
    created_at: float = field(default_factory=time.time)


class ProtocolRegistry:
    def __init__(self):
        self.requests: dict[str, ProtocolState] = {}

    def create(self, kind, sender, target, payload="", work_version=None, task_id=None):
        request_id = f"req_{secrets.token_hex(6)}"
        state = ProtocolState(request_id, kind, sender, target, "pending", payload, work_version, task_id)
        self.requests[request_id] = state
        return state

    def match_response(self, response_type, request_id, approve, from_agent, to_agent):
        state = self.requests.get(request_id)
        if not state or state.status != "pending":
            return False
        expected = {"shutdown": "shutdown_response", "plan_approval": "plan_approval_response"}.get(state.type)
        if response_type != expected or from_agent != state.target or to_agent != state.sender:
            return False
        state.status = "approved" if approve else "rejected"
        return True


def submit_plan(team, name, plan):
    with team.tasks.store.lock():
        version, task_id = team.tasks.current_work_identity(name)
        with team._lock:
            if name not in team.active:
                return f"Teammate '{name}' is not active"
            if team.plan_gates.get(name) == "pending":
                return "A plan is already waiting for review."
            state = team.protocols.create("plan_approval", name, "lead", plan, version, task_id)
            team.plan_gates[name] = "pending"
            team.plan_request_ids[name] = state.request_id
            team.active[name] = "waiting_approval"
    team.bus.send(name, "lead", plan, "plan_approval_request", {"request_id": state.request_id})
    return f"Plan submitted ({state.request_id}). Wait for Lead's decision."


def request_plan(team, name, task):
    with team._lock:
        if name not in team.active:
            return f"Teammate '{name}' is not active"
        team.plan_gates[name] = "required"
        team.plan_request_ids.pop(name, None)
    team.bus.send("lead", name, task, "plan_request")
    return f"Plan requested from {name}"


def review_plan(team, request_id, approve, feedback=""):
    with team.tasks.store.lock():
        with team._lock:
            state = team.protocols.requests.get(request_id)
            if not state or state.type != "plan_approval":
                return f"Request {request_id} is not a plan"
            if state.status != "pending":
                return f"Request {request_id} already {state.status}"
            if (state.work_version, state.task_id) != team.tasks.current_work_identity(state.sender):
                return f"Request {request_id} belongs to an earlier assignment"
            if team.plan_request_ids.get(state.sender) != request_id:
                return f"Request {request_id} is not the current plan"
            state.status = "approved" if approve else "rejected"
    content = feedback or ("Plan approved." if approve else "Revise the plan and submit it again.")
    team.bus.send("lead", state.sender, content, "plan_approval_response", {"request_id": request_id, "approve": approve})
    return f"Plan {state.status} ({request_id})"


def apply_plan_response(team, name, message):
    metadata = message.get("metadata", {})
    request_id = metadata.get("request_id")
    with team.tasks.store.lock():
        with team._lock:
            state = team.protocols.requests.get(request_id)
            valid = (message.get("from") == "lead" and message.get("to") == name
                     and team.plan_request_ids.get(name) == request_id
                     and state is not None and state.type == "plan_approval"
                     and state.sender == name and state.target == "lead"
                     and state.status in {"approved", "rejected"}
                     and (state.work_version, state.task_id) == team.tasks.current_work_identity(name)
                     and metadata.get("approve", False) == (state.status == "approved"))
            if not valid:
                return False, "[Ignored plan response: request mismatch]"
            team.plan_gates[name] = state.status
            team.plan_request_ids.pop(name, None)
            team.active[name] = "working"
            return True, f"[Plan {state.status}] {message['content']}"


def request_shutdown(team, name):
    with team._lock:
        if name not in team.active:
            return f"Teammate '{name}' is not active"
        state = team.protocols.create("shutdown", "lead", name)
    team.bus.send("lead", name, "Finish the current step and shut down.", "shutdown_request", {"request_id": state.request_id})
    return f"Shutdown requested from {name} ({state.request_id})"

