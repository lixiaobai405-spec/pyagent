"""所有工具经过同一权限/钩子/错误处理路径。"""


class ToolExecutor:
    def __init__(self, registry, hooks, background=None, stop_event=None):
        self.registry = registry
        self.hooks = hooks
        self.background = background
        self.stop_event = stop_event

    def execute(self, call):
        try:
            if self.stop_event is not None and self.stop_event.is_set():
                return "Error: Tool cancelled because the host stopped before execution."
            if not isinstance(call.input, dict):
                return "Error: tool input must be an object"
            blocked = self.hooks.trigger("PreToolUse", call)
            if blocked:
                return str(blocked)
            if self.stop_event is not None and self.stop_event.is_set():
                return "Error: Tool cancelled because the host stopped during approval."
            tool = self.registry.get(call.name)
            if tool is None:
                return f"Unknown tool: {call.name}"
            if self.background is not None and call.name == "bash" and call.input.get("run_in_background") is True:
                ident = self.background.start(call)
                return f"[Background task {ident} started] Result will arrive as a task_notification."
            result = str(tool.handler(**call.input))
            self.hooks.trigger("PostToolUse", call, result)
            return result
        except Exception as exc:
            return f"Error: {type(exc).__name__}: {exc}"
