"""工具运行前的权限策略；模型不能通过工具说明自行授权。"""

import threading

from ..core.models import ToolCall


class PermissionPolicy:
    DENY_LIST = ("rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if=")

    def __init__(self, workspace, console):
        self.workspace = workspace
        self.console = console
        self.mcp_policies: dict[str, str] = {}

    def _approve(self, description, kind):
        if threading.current_thread() is not threading.main_thread():
            return f"Permission denied: interactive {kind} approval is unavailable during an asynchronous turn"
        self.console.print(f"[permission] {description}")
        return None if self.console.ask("  Allow? [y/N] ").strip().lower() in {"y", "yes"} else "Permission denied by user"

    def check(self, call: ToolCall):
        if call.name == "bash":
            command = call.input.get("command", "")
            if not isinstance(command, str):
                return "Permission denied: shell command must be a string"
            for pattern in self.DENY_LIST:
                if pattern in command:
                    return f"Permission denied: '{pattern}' is on the deny list"
            return self._approve(f"shell command\n  {command}", "shell")
        if call.name in {"read_file", "write_file", "edit_file"}:
            path = call.input.get("path", "")
            if not isinstance(path, str):
                return "Permission denied: path must be a string"
            try:
                self.workspace.resolve(path)
            except ValueError:
                return "Permission denied: path is outside the workspace"
        if call.name.startswith("mcp__") and self.mcp_policies.get(call.name, "confirm") != "allow":
            return self._approve(f"MCP tool: {call.name}", "MCP")
        return None
