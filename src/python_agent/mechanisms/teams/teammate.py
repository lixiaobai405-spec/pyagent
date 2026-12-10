"""队友工具组装、模型循环、idle 认领和退出清理。"""
from ...core.prompts import skill_catalog_prompt
from ...tools.base import Tool, object_schema
from ..tasks.tools import build_tools


def build_worker_tools(team, name):
    def cwd():
        if name not in team.tasks.assignments and not team.tasks.owner_task(name):
            raise ValueError("Claim a Task before using workspace tools")
        return team.worktrees.cwd_for_owner(name)
    string = {"type": "string"}
    tools = team.base_tools_factory(cwd) + build_tools(team.tasks, owner=name, lead=False)
    tools += [
        Tool("send_message", "Send intermediate coordination.", object_schema({"to": string, "content": string}, ["to", "content"]), lambda to, content: team._send(name, to, content)),
        Tool("submit_plan", "Submit a plan and wait for lead approval.", object_schema({"plan": string}, ["plan"]), lambda plan: team.submit_plan(name, plan)),
    ]
    return tools


def execute_tool(team, name, executor, call):
    gate = team.plan_gates.get(name, "not_required")
    if call.name in {"bash", "write_file", "edit_file"} and gate not in {"not_required", "approved"}:
        return f"Blocked: plan status is {gate}."
    return executor.execute(call)


def run_teammate(team, name, role, prompt, task_id, require_plan):
    try:
        tools = build_worker_tools(team, name)
        skills = team.skills.view() if team.skills is not None else None
        if skills is not None:
            tools.extend(skills.tools())
        executor = team.executor_factory(tools)
        if task_id:
            task = team.tasks.load_task(task_id)
            prompt += f"\n[Assigned task {task.id}] {task.subject}\n{task.description}\nWork directory: {team.worktrees.cwd_for_owner(name)}"
        if require_plan:
            prompt += "\n[Plan required] Submit a plan and wait for Lead approval before writing or running shell commands."
        messages = [{"role": "user", "content": prompt}]
        system = f"You are '{name}', a {role}. Complete tasks using tools. Address the coordinator as 'lead'. Assigned tasks are already claimed. Submit requested plans before writing; wait for approval. Final text is delivered to Lead."
        turns = 0
        while not team._stopped():
            if handle_inbox(team, name, team.bus.read_inbox(name), messages):
                break
            if turns >= team.max_turns:
                team._send(name, "lead", f"Reached max_turns={team.max_turns}", "error")
                break
            with team._lock:
                team.active[name] = "working"
            current_system = system
            if skills is not None:
                current_system += "\n\n" + skill_catalog_prompt(skills.catalog(pin_for_tools=True))
            response = team.model.complete(messages, system=current_system, tools=[tool.schema() for tool in tools], max_tokens=8000)
            turns += 1
            messages.append({"role": "assistant", "content": response.content})
            if response.tool_calls:
                results = []
                for call in response.tool_calls:
                    if team._stopped():
                        break
                    output = execute_tool(team, name, executor, call)
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": str(output)})
                messages.append({"role": "user", "content": results})
                continue
            gate = team.plan_gates.get(name, "not_required")
            if gate != "pending" and response.text.strip():
                team._send(name, "lead", response.text.strip(), "result")
            waiting = gate == "pending"
            if not waiting:
                team.tasks.release_completed_assignment(name)
                team._send(name, "lead", "Waiting for more work.", "idle_notification")
            with team._lock:
                team.active[name] = "waiting_approval" if waiting else "idle"
            while not team._stopped():
                if team._closed.wait(0.2):
                    break
                inbox, task = team.take_idle_work(name)
                if inbox:
                    if handle_inbox(team, name, inbox, messages):
                        return
                    break
                if task:
                    messages.append({"role": "user", "content": f"[Auto-claimed task {task.id}] {task.subject}\n{task.description}\nWork directory: {team.worktrees.cwd_for_owner(name)}"})
                    break
    except Exception as exc:
        team._send(name, "lead", f"{type(exc).__name__}: {exc}", "error")
    finally:
        try:
            team.tasks.release_owner(name)
        except Exception as exc:
            team._send(name, "lead", f"Assignment cleanup failed: {exc}", "error")
        with team._lock:
            team.active.pop(name, None)
            team.plan_gates.pop(name, None)
            team.plan_request_ids.pop(name, None)




def handle_inbox(team, name, inbox, messages):
    for msg in inbox:
        kind = msg.get("type", "message")
        if kind == "shutdown_request":
            request_id = msg.get("metadata", {}).get("request_id")
            with team._lock:
                state = team.protocols.requests.get(request_id)
                valid = (msg.get("from") == "lead" and msg.get("to") == name
                         and state is not None and state.type == "shutdown"
                         and state.sender == "lead" and state.target == name and state.status == "pending")
            if valid:
                team._send(name, "lead", "Shutting down gracefully.", "shutdown_response", {"request_id": request_id, "approve": True})
                return True
        elif kind == "plan_approval_response":
            _, notice = team.apply_plan_response(name, msg)
            messages.append({"role": "user", "content": notice})
        elif kind in {"message", "plan_request"}:
            messages.append({"role": "user", "content": f"[{kind} from {msg['from']}] {msg['content']}"})
    return False

