"""所有工具经过同一权限/钩子/错误处理路径。"""

from contextlib import nullcontext
from dataclasses import replace
import json

from ..core.models import ShellApprovalUnavailable
from .shell import ShellText


class ToolExecutor:
    def __init__(self, registry, hooks, background=None, stop_event=None, trace=None,
                 *, permissions=None, bind_shell=None, verification=None, repetition=None):
        self.registry = registry
        self.hooks = hooks
        self.background = background
        self.stop_event = stop_event
        self.trace = trace
        self.permissions = permissions
        self.bind_shell = bind_shell
        self.verification = verification
        self.repetition = repetition

    def execute(self, call, *, foreground=False, verification_name=None, request=None):
        tool = self.registry.get(call.name) if isinstance(call.name, str) else None
        error = None
        if not isinstance(call.input, dict):
            error = "Error: tool input must be an object"
        elif tool is not None:
            detail = tool.input_error(call.input)
            if detail:
                error = f"Error: Invalid arguments for {tool.name}: {detail}"
        if error is None and tool is not None and call.name == "verify_project" and self.verification is not None:
            try:
                name = call.input["name"]
                check = self.verification.select(name)
            except ValueError as exc:
                error = f"Error: {exc}"
            else:
                expanded = replace(call, name="bash", input={
                    "command": check.command, "arguments": list(check.arguments),
                    "run_in_background": call.input.get("run_in_background", False),
                    **({"output_mode": call.input["output_mode"]} if "output_mode" in call.input else {}),
                })
                return self.execute(expanded, foreground=foreground, verification_name=name, request=request)
        # Rejected arguments have no useful target to show or save in the trace.
        traced_call = replace(call, input={}) if error else call
        epoch = self.repetition.epoch if self.repetition is not None else None
        model_tool = "verify_project" if verification_name is not None else None
        with self.trace.tool(traced_call, model_tool=model_tool, request=request) if self.trace else nullcontext() as step:
            result = self._execute(call, tool, error, step, foreground=foreground,
                                   verification_name=verification_name)
        if self.repetition is not None and tool is not None and not error:
            if isinstance(result, ShellText):
                self.repetition.shell(call, result.cwd, result.outcome, epoch)
            elif call.name == "read_artifact":
                self.repetition.archive(call, result, epoch)
        return result

    def _execute(self, call, tool, error, step, *, foreground, verification_name):
        status, summary, dispatched = "error", None, False
        verification_run = None
        try:
            if self.stop_event is not None and self.stop_event.is_set():
                status = "cancelled"
                return "Error: Tool cancelled because the host stopped before execution."
            if error:
                summary = "参数校验失败"
                return error
            if tool is None:
                return f"Unknown tool: {call.name}"
            shell_cwd, shell_handler = None, None
            if call.name == "bash" and self.bind_shell is not None:
                running_check = self.verification is not None and self.verification.is_running()
                rules = (foreground and self.permissions is not None and self.permissions.mode == "rules"
                         and call.input.get("run_in_background") is not True)
                if rules or verification_name is not None or running_check or self.repetition is not None:
                    shell_cwd, shell_handler = self.bind_shell()
                if running_check and self.verification.is_running(shell_cwd):
                    return "Error: A project check is running in this directory. Wait for its receipt."
            blocked = (self.permissions.check(call, foreground=foreground, shell_cwd=shell_cwd)
                       if self.permissions is not None else None)
            if not blocked:
                blocked = self.hooks.trigger("PreToolUse", call)
            if blocked:
                status = "denied" if str(blocked).startswith("Permission denied") else "failed"
                if isinstance(blocked, ShellApprovalUnavailable):
                    summary = "Shell 审批通道不可用"
                    return blocked
                return str(blocked)
            if self.stop_event is not None and self.stop_event.is_set():
                status = "cancelled"
                return "Error: Tool cancelled because the host stopped during approval."
            if self.registry.get(call.name) is not tool:
                return f"Error: Tool {call.name} changed before execution; retry with the current tool."
            if (call.name == "bash" and verification_name is None and self.repetition is not None
                    and shell_cwd is not None and (previous := self.repetition.repeated_shell(call, shell_cwd))):
                status = "repeat_skipped"
                if step is not None:
                    step.returned(previous)
                return previous
            if verification_name is not None:
                if self.background is not None and self.background.is_busy(shell_cwd):
                    return "Error: A background command is running in this directory. Wait before checking fresh reports."
                verification_run = self.verification.start(verification_name, shell_cwd)
            if self.background is not None and call.name == "bash" and call.input.get("run_in_background") is True:
                options = {"step": step} if step is not None else {}
                if verification_run is not None:
                    options["verification_run"] = verification_run
                ident = self.background.start(call, **options)
                dispatched = True
                return f"[Background task {ident} started] Result will arrive as a task_notification."
            handler = shell_handler or tool.handler
            options = dict(call.input)
            if verification_run is not None:
                options["verification_run"] = verification_run
            output = handler(**options)
            result = output if isinstance(output, str) else str(output)
            self.hooks.trigger("PostToolUse", call, result)
            if step is not None:
                step.returned(result)
                is_error = call.name != "read_file" and result.startswith(
                    ("Error:", "Blocked:", "Permission denied"))
                status = "failed" if is_error else "ok"
                status = step.process_status or status
                if status == "ok" and call.name == "read_file":
                    summary = f"返回 {len(result.splitlines())} 行"
                elif status == "ok" and call.name in {"write_file", "edit_file"}:
                    summary = "文件已更新"
                elif status == "ok" and call.name in {"claim_task", "web_search", "web_fetch", "Workflow"}:
                    try:
                        payload = json.loads(result)
                    except ValueError:
                        pass
                    else:
                        if not isinstance(payload, dict):
                            pass
                        elif payload.get("status") == "error":
                            status = "failed"
                        elif call.name == "web_search":
                            sources = payload.get("sources")
                            if isinstance(sources, list):
                                summary = f"返回 {len(sources)} 条来源"
                        elif call.name == "Workflow" and isinstance(payload.get("task"), dict):
                            task_status = payload["task"].get("status")
                            if task_status in ("failed", "blocked", "incomplete"):
                                status = "failed"
                            elif task_status in ("canceled", "cancelled"):
                                status = "cancelled"
            return result
        except KeyboardInterrupt:
            status = "cancelled"
            raise
        except TimeoutError as exc:
            status = "timeout"
            return f"Error: {type(exc).__name__}: {exc}"
        except Exception as exc:
            return f"Error: {type(exc).__name__}: {exc}"
        finally:
            if verification_run is not None and not dispatched:
                verification_run.mark_unfinished()
            if step is not None and not dispatched:
                step.finish(status, summary)
