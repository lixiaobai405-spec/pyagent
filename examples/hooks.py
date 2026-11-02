"""生命周期回调：观察正常执行，并在执行前阻止调用。"""

from python_agent.core.models import ToolCall
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.tools.base import Tool, object_schema
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry


def main():
    events = []
    hooks = HookRegistry()
    hooks.register("PreToolUse", lambda call: events.append(f"before:{call.name}"))
    hooks.register("PostToolUse", lambda call, result: events.append(f"after:{result}"))
    hooks.register("PreToolUse", lambda call: "Blocked by demo hook" if call.input.get("name") == "blocked" else None)
    tool = Tool("greet", "Return a greeting.", object_schema({"name": {"type": "string"}}, ["name"]), lambda name: f"Hello {name}")
    executor = ToolExecutor(ToolRegistry([tool]), hooks)
    print(executor.execute(ToolCall("ok", "greet", {"name": "student"})))
    print(executor.execute(ToolCall("blocked", "greet", {"name": "blocked"})))
    assert events == ["before:greet", "after:Hello student", "before:greet"]
    print(events)


if __name__ == "__main__":
    main()
