"""工具运行前的权限策略；模型不能通过工具说明自行授权。"""

import json
import threading

from ..core.models import ShellApprovalUnavailable, ToolCall
from ..infrastructure.agent_home import StorageError, atomic_json, checked_path
from ..infrastructure.locking import file_lock
from ..tools.shell import shell_target
from .trace.privacy import visible_text


FULL_ACCESS = "full-access"
APPROVAL_MODES = ("ask", "rules", "no-prompt", FULL_ACCESS)


class GlobalFullAccess:
    def __init__(self, home):
        self.path = home.root / "permissions.json"
        self.lock = home.root / "permissions.lock"

    def enabled(self):
        try:
            payload = json.loads(checked_path(self.path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return (isinstance(payload, dict) and type(payload.get("schema_version")) is int
                and payload["schema_version"] == 1 and payload.get("full_access") is True)

    def set_enabled(self, enabled):
        try:
            path = checked_path(self.path)
            if not enabled and not path.exists():
                return
            with file_lock(checked_path(self.lock)):
                atomic_json(checked_path(path), {"schema_version": 1, "full_access": enabled})
        except (OSError, StorageError) as exc:
            raise StorageError("无法保存全局完全访问设置，请检查用户数据目录权限。") from exc


class PermissionPolicy:
    DENY_LIST = ("rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if=")

    def __init__(self, workspace, console, trace=None, *, full_access=None):
        self.workspace = workspace
        self.console = console
        self.trace = trace
        self.mcp_policies: dict[str, str] = {}
        self._mode = "ask"
        self._full_access = full_access
        self._shell_rules = set()

    @property
    def mode(self):
        if self._full_access is not None and self._full_access.enabled():
            return FULL_ACCESS
        return self._mode

    def allows_full_access(self):
        return self.mode == FULL_ACCESS

    def set_mode(self, mode):
        if mode not in APPROVAL_MODES:
            raise ValueError("未知审批模式。")
        if self._full_access is not None:
            self._full_access.set_enabled(mode == FULL_ACCESS)
            if mode == FULL_ACCESS:
                return
        self._mode = mode

    def _can_approve(self, foreground):
        if hasattr(self.console, "can_approve"):
            return self.console.can_approve(foreground)
        return threading.current_thread() is threading.main_thread()

    def _approve(self, description, kind, *, rule=None, foreground=False):
        step = self.trace.current_step.get() if self.trace else None
        if (kind == "shell" and not foreground) or not self._can_approve(foreground):
            if kind == "shell":
                if step is not None:
                    step.approval("unavailable")
                return ShellApprovalUnavailable("Interactive shell approval is unavailable in this execution context.")
            return f"Permission denied: interactive {kind} approval is unavailable during an asynchronous turn"
        if step is not None:
            step.approval("waiting")
        exact = description.replace("\r\n", "\n")
        try:
            answer, rule = self._read_approval(description, exact, step, rule)
        except EOFError:
            if kind != "shell":
                raise
            if step is not None:
                step.approval("unavailable")
            return ShellApprovalUnavailable("The interactive approval channel is closed.")
        if answer.startswith("Permission denied:"):
            return answer
        if answer == "a" and rule:
            self._shell_rules.add(rule)
        approved = answer in {"y", "yes"} or (answer == "a" and rule is not None)
        if step is not None:
            step.approval("approved" if approved else "denied")
        return None if approved else "Permission denied by user"

    def _read_approval(self, description, exact, step, rule):
        if hasattr(self.console, "review"):
            if visible_text(exact) != exact:
                if step is not None:
                    step.approval("denied")
                return "Permission denied: command contains hidden terminal characters", rule
            sensitive = bool(self.trace and (self.trace.privacy.private_command(exact)
                             or self.trace.privacy.text(exact, len(exact)) != exact))
            if sensitive:
                rule = None
            return self.console.review(exact, sensitive=sensitive, allow_rule=rule is not None), rule
        return self._review_text(description, exact, step, rule), rule

    def _review_text(self, description, exact, step, rule):
        if step is not None:
            if self.trace.privacy.text(exact, len(exact)) != exact:
                if (not self.console.can_reveal() or
                        self.console.ask("命令含可能的敏感内容。在当前终端显示完整命令以核对？[y/N] ").strip().lower()
                        not in {"yes", "y"}):
                    step.approval("denied")
                    return "Permission denied: full command was not reviewed"
                if visible_text(exact) != exact:
                    step.approval("denied")
                    return "Permission denied: command contains hidden terminal characters"
        self.console.print(f"[permission] {description}")
        prompt = "  Allow? [y/N/a，a 表示本会话记住] " if rule else "  Allow? [y/N] "
        return self.console.ask(prompt).strip().lower()

    def check(self, call: ToolCall, *, foreground=False, shell_cwd=None):
        mode = self.mode
        full_access = mode == FULL_ACCESS
        if call.name == "bash":
            command = call.input.get("command", "")
            if not isinstance(command, str):
                return "Permission denied: shell command must be a string"
            arguments = call.input.get("arguments", [])
            if not isinstance(arguments, list) or any(not isinstance(value, str) for value in arguments):
                return "Permission denied: command arguments must be strings"
            values = [command, *arguments]
            exact = " ".join(values)
            if not full_access:
                for pattern in self.DENY_LIST:
                    if pattern in exact:
                        return f"Permission denied: '{pattern}' is on the deny list"
            for value in values:
                normalized = value.replace("\r\n", "\n")
                if visible_text(normalized) != normalized:
                    return "Permission denied: command contains hidden terminal characters"
            if full_access:
                return self._allow_by_mode(mode)
            argv = "arguments" in call.input
            target = shell_target(call.input)
            description = f"{'executable and arguments' if argv else 'shell command'}\n  {target}"
            needs_background_approval = call.input.get("run_in_background") is True and mode != "no-prompt"
            if not foreground or needs_background_approval or mode == "ask":
                return self._approve(description, "shell", foreground=foreground)
            rule = (shell_cwd, argv, target) if mode == "rules" and shell_cwd is not None else None
            if mode == "no-prompt" or (rule and rule in self._shell_rules):
                return self._allow_by_mode(mode)
            if rule:
                description += f"\n  执行目录 {shell_cwd}"
            return self._approve(description, "shell", rule=rule, foreground=foreground)
        if call.name in {"read_file", "write_file", "edit_file"}:
            path = call.input.get("path", "")
            if not isinstance(path, str):
                return "Permission denied: path must be a string"
            try:
                self.workspace.resolve(path, allow_outside=full_access or call.name == "read_file",
                                       include_agent_home=full_access)
            except ValueError:
                return "Permission denied: path is outside the workspace"
        if call.name.startswith("mcp__") and self.mcp_policies.get(call.name, "confirm") != "allow":
            if full_access:
                return self._allow_by_mode(mode)
            return self._approve(f"MCP tool: {call.name}", "MCP", foreground=foreground)
        return None

    def _allow_by_mode(self, mode):
        step = self.trace.current_step.get() if self.trace else None
        if step is not None:
            step.approval(mode)
