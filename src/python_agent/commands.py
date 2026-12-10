"""斜杠命令只解释用户输入；任务执行仍交给同一个 AgentLoop。"""

from contextlib import nullcontext
import json

from .context_cli import CONTEXT_INTERACTIVE_ONLY, CONTEXT_MEMORY_USAGE, CONTEXT_NOTE_USAGE, CONTEXT_REBUILD_USAGE
from .core.models import ToolCall, TurnResult
from .memory_cli import MEMORY_INTERACTIVE_USAGE
from .mechanisms.project_overview import ProjectOverview, ProjectOverviewError, compare_overviews
from .mechanisms.trace.privacy import visible_text
from .permissions_cli import PERMISSIONS_INTERACTIVE_ONLY, PERMISSIONS_USAGE

CLEAR_ALIASES = frozenset({"clear", "stop", "off", "reset", "none", "cancel"})
MCP_USAGE = ("/mcp list | /mcp connect docs_local [目录] | /mcp connect ibm_weather | "
             "/mcp connect microsoft_learn | /mcp connect amap_maps | /mcp connect context7 | "
             "/mcp disconnect <服务名>")
MCP_PREFERENCES_USAGE = "/mcp save <服务名> [目录] | /mcp remove-saved <服务名> | /mcp connect-saved"
SESSION_TRACE_USAGE = "/trace session | /trace turn <编号或轮次 ID> [步骤]"
SKILLS_USAGE = "/skills list | /skills enable <来源:名称> | /skills disable <来源:名称> | /skills reload"


class CommandRouter:
    def __init__(self, goal, tasks, teams, context, usage=None, trace_history=None, trace=None, mcp=None,
                 mcp_preferences=None, *, project_reader=None, agent_cwd=None, session_trace=None, skills=None):
        self.goal, self.tasks, self.teams, self.context = goal, tasks, teams, context
        self.usage = usage
        self.trace_history, self.trace = trace_history, trace
        self.session_trace = session_trace
        self.mcp = mcp
        self.mcp_preferences = mcp_preferences
        self.project_reader, self.agent_cwd = project_reader, agent_cwd
        self.skills = skills

    def _skills_command(self, args):
        if args == ["list"]:
            entries = [f"{entry.qualified_name} · {'已启用' if entry.enabled else '已停用'}"
                       + (" · 默认" if entry.is_default else "") for entry in self.skills.entries()]
            lines = ["技能目录（当前工作区）", *(entries or ["无"])]
            issues, notices = self.skills.issues, self.skills.notices
        elif args == ["reload"]:
            report = self.skills.reload()
            lines = ["已刷新技能目录（当前工作区）",
                     f"新增：{', '.join(report.added) or '无'}",
                     f"更新：{', '.join(report.changed) or '无'}",
                     f"移除：{', '.join(report.removed) or '无'}"]
            lines.extend(f"默认变化 · {change.name} · {change.previous or '无'} → {change.current or '无'}"
                         for change in report.default_changes)
            issues, notices = report.issues, report.notices
        elif len(args) == 2 and args[0] in {"enable", "disable"}:
            action, name = args
            enable = action == "enable"
            try:
                changed = self.skills.enable(name) if enable else self.skills.disable(name)
            except (OSError, ValueError) as error:
                return TurnResult("", "error", visible_text(str(error)))
            status = "已启用" if enable else "已停用"
            scope = "当前工作区" if changed else "当前工作区 · 状态未变"
            return TurnResult(f"{name} · {status}（{scope}）", "status")
        else:
            return TurnResult("", "error", f"用法：{SKILLS_USAGE}")
        lines.extend(notices)
        if issues:
            lines.extend(("扫描或读取问题", *issues))
        return TurnResult("\n".join(visible_text(line) for line in lines), "status")

    def _project_command(self, query, state):
        if query != "/project":
            return TurnResult("用法：/project", "status")
        project = state.project_overview
        try:
            root = self.agent_cwd()
        except (OSError, RuntimeError, ValueError, TypeError):
            project.invalidate()
            return TurnResult("", "error", "无法获取当前项目的工作目录。")
        project.current_for(root)
        try:
            overview = self.project_reader.scan(root)
        except ProjectOverviewError as error:
            project.invalidate()
            return TurnResult("", "error", f"项目概览采集失败：{error}")
        previous = project.last_successful
        changes = compare_overviews(previous, overview) if isinstance(previous, ProjectOverview) else ()
        text = overview.text
        if changes:
            text += "\n\n## 自上次概览观察到的变化\n" + "\n".join(changes)
        project.accept(overview)
        return TurnResult(text, "status")

    def _is_manual_mcp_action(self, parts):
        return (len(parts) >= 3 and parts[1] in {"connect", "disconnect"} and parts[2] in self.mcp.MANUAL_TOOLS
                and (len(parts) == 3 or (parts[1] == "connect" and parts[2] == self.mcp.LOCAL_NAME)))

    def _mcp_usage(self):
        return f"{MCP_USAGE}\n{MCP_PREFERENCES_USAGE}" if self.mcp_preferences is not None else MCP_USAGE

    @staticmethod
    def _mcp_directory(parts, *, require_quotes=False):
        if len(parts) < 4:
            return None
        directory = parts[3]
        if len(directory) >= 2 and directory[0] == directory[-1] and directory[0] in "\"'":
            return directory[1:-1]
        if require_quotes and any(character.isspace() for character in directory):
            raise ValueError("含空格的文档目录请使用引号。")
        return directory

    def _mcp_status(self):
        if self.mcp_preferences is None:
            return TurnResult(self.mcp.status(), "status")
        status, reason = "status", ""
        try:
            saved = [f"{item.name} ({item.directory})" if item.directory is not None else item.name
                     for item in self.mcp_preferences.list()]
        except ValueError as error:
            saved, status, reason = ["无法读取"], "error", str(error)
        connected = self.mcp.connected_statuses()
        return TurnResult("\n".join(("可用 MCP 服务", " · ".join(self.mcp.MANUAL_TOOLS),
                                    "已保存（当前工作区）", "\n".join(saved or ["无"]),
                                    "已连接（当前会话）", "\n".join(connected or ["无"]))), status, reason)

    def _mcp_command(self, query, run_mcp):
        parts = query.split(maxsplit=3)
        if parts in (["/mcp"], ["/mcp", "list"]):
            return self._mcp_status()
        try:
            if self._is_manual_mcp_action(parts):
                action, name = parts[1:3]
                directory = self._mcp_directory(parts)
                run = lambda: self._run_mcp_action(action, name, directory)
            elif self.mcp_preferences is None:
                return TurnResult(self._mcp_usage(), "status")
            elif len(parts) >= 3 and parts[1] == "save":
                item = self.mcp_preferences.save(parts[2], self._mcp_directory(parts, require_quotes=True))
                return TurnResult(f"已保存 {item.name} 到当前工作区。", "status")
            elif len(parts) == 3 and parts[1] == "remove-saved":
                removed = self.mcp_preferences.remove(parts[2])
                text = f"已移除保存项 {parts[2]}。" if removed else f"当前工作区未保存 {parts[2]}。"
                return TurnResult(text, "status")
            elif parts == ["/mcp", "connect-saved"]:
                saved = self.mcp_preferences.list()
                if not saved:
                    return TurnResult("当前工作区没有已保存的 MCP 服务。请先使用 /mcp save <服务名>。", "status")
                run = lambda: self._connect_saved_mcp(saved)
            else:
                return TurnResult(self._mcp_usage(), "status")
        except ValueError as error:
            return TurnResult("", "error", str(error))
        return run_mcp(run) if run_mcp is not None else run()

    def _connect_saved_mcp(self, saved):
        lines, failures = [], 0
        for item in saved:
            result = self._run_mcp_action("connect", item.name, item.directory, saved=True)
            if result.status == "error":
                failures += 1
                lines.append(f"{item.name} 连接失败 · {result.reason}")
            else:
                lines.append(result.text)
        text = "\n".join([f"已连接 {len(saved) - failures} 项，失败 {failures} 项。", *lines])
        return TurnResult(text, "error", "有 MCP 服务未连接。") if failures else TurnResult(text, "status")

    def _run_mcp_action(self, action, name, directory, *, saved=False):
        call = ToolCall(f"manual-{action}", f"mcp_{action}", {"name": name})
        with self.trace.tool(call) if self.trace else nullcontext() as step:
            status = "error"
            try:
                if action == "disconnect":
                    text = self.mcp.disconnect_manual(name)
                elif saved:
                    text = self.mcp.connect_saved(name, directory)
                else:
                    text = self.mcp.connect_manual(name, directory)
                status = "ok"
                return TurnResult(text, "status")
            except TimeoutError as error:
                status = "timeout"
                return TurnResult("", "error", str(error))
            except (ValueError, RuntimeError) as error:
                return TurnResult("", "error", str(error))
            except KeyboardInterrupt:
                status = "cancelled"
                raise
            finally:
                if step is not None:
                    step.finish(status)

    def _trace_command(self, args):
        try:
            if args[:1] not in (["session"], ["turn"]):
                text = self.trace_history.query(args, latest=self.trace.latest_id)
            elif self.session_trace is None:
                text = "当前是临时会话。可使用 /trace 或 /trace list 查询执行记录。"
            elif args == ["session"] or args[0] == "turn" and 2 <= len(args) <= 3:
                text = self.session_trace.query(args[1:])
            else:
                text = f"用法：{SESSION_TRACE_USAGE}"
        except (OSError, ValueError) as exc:
            text = str(exc) if isinstance(exc, ValueError) else "无法读取会话数据。请检查用户数据目录及权限。"
        return TurnResult(text, "status")

    def handle(self, query, state, *, run_mcp=None):
        """返回 (要执行的请求, 可直接显示的结果)，两者只使用一个。"""
        command = query.split(maxsplit=1)[:1]
        if command == ["/context"]:
            return None, TurnResult(CONTEXT_INTERACTIVE_ONLY, "status")
        if command == ["/permissions"]:
            return None, TurnResult(PERMISSIONS_INTERACTIVE_ONLY, "status")
        if command == ["/attach"]:
            return None, TurnResult("/attach 是交互命令，请先进入终端会话。", "status")
        if command == ["/memory"]:
            return None, TurnResult("/memory 是终端交互命令。离线查询可用 --memory list 或 --memory show。", "status")
        if self.project_reader is not None and command == ["/project"]:
            return None, self._project_command(query, state)
        if self.mcp is not None and command == ["/mcp"]:
            return None, self._mcp_command(query, run_mcp)
        if self.skills is not None and command == ["/skills"]:
            return None, self._skills_command(query.split()[1:])
        if self.trace_history is not None and command == ["/trace"]:
            return None, self._trace_command(query.split()[1:])
        if query == "/usage" or query.startswith("/usage "):
            parts = query.split()[1:]
            details = "--details" in parts
            scopes = [part for part in parts if part != "--details"]
            try:
                if len(scopes) > 1 or self.usage is None:
                    raise ValueError("用法：/usage [turn|session|today|all] [--details]")
                return None, TurnResult(self.usage.report(scopes[0] if scopes else "session", details), "status")
            except ValueError as exc:
                return None, TurnResult(str(exc), "status")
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
            return None, TurnResult("/goal 条件 | /goal | /goal clear | /tasks | /team | /compact\n"
                                    "/project 查看或刷新当前目录的项目概览\n"
                                    f"{PERMISSIONS_USAGE} 查看或切换审批方式\n"
                                    "/model 按服务商查看并选择模型 | /model use <简称>\n"
                                    "/attach <路径> | --clipboard | --list | --remove <编号> | --clear | --reuse <轮次:附件>\n"
                                    f"{CONTEXT_NOTE_USAGE}\n{CONTEXT_MEMORY_USAGE}\n{CONTEXT_REBUILD_USAGE}\n"
                                    f"{MEMORY_INTERACTIVE_USAGE}\n"
                                    "/usage [turn|session|today|all] [--details]\n"
                                    "/trace [list | <轮次 ID> [步骤] | <步骤>] [--failed]\n"
                                    f"{SESSION_TRACE_USAGE}\n"
                                    f"{self._mcp_usage()}\n"
                                    f"{SKILLS_USAGE}\n"
                                    "/help | /quit", "status")
        return query, None
