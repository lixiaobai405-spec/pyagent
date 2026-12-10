"""Command-line entry point. Help and demo never create a live API client."""

import argparse
import asyncio
from contextlib import contextmanager, ExitStack, nullcontext
from dataclasses import replace
from pathlib import Path
import sys
import time

from . import __version__
from .config import ConfigError, Settings
from .context_cli import CONTEXT_INTERACTIVE_ONLY
from .infrastructure.agent_home import StorageError, WorkspaceStorage, resolve_agent_home
from .memory_cli import MEMORY_OFFLINE_USAGE, run_offline_memory
from .mechanisms.memory.models import MEMORY_STATUSES
from .permissions_cli import PERMISSIONS_INTERACTIVE_ONLY


def parser():
    result = argparse.ArgumentParser(description="Python Agent：统一工具、任务、记忆、工作流和目标闭环")
    result.add_argument("prompt", nargs="?", help="单次任务；省略时进入交互模式")
    result.add_argument("--workspace", type=Path, help="工具工作目录（默认当前目录）")
    result.add_argument("--agent-home", type=Path, help="用户数据目录（默认 PYAGENT_HOME、源码检出的 .pyagent-path 或 ~/.pyagent）")
    result.add_argument("--env-file", type=Path, default=Path.cwd() / ".env", help="显式配置文件（默认当前目录的 .env）")
    result.add_argument("--model", metavar="简称", help="从用户数据目录的 models.toml 选择模型")
    result.add_argument("--tui", action="store_true", help="以交互终端界面打开聊天（需要 tui 可选依赖）")
    result.add_argument("--tui-clipboard-ctrl-v", action="store_true", help="在终端透传 Ctrl+V 时由聊天界面处理粘贴")
    result.add_argument("--max-turns", type=int, help="覆盖单轮任务的模型调用次数上限")
    result.add_argument("--verify", action="store_true", help="为任务启用项目必跑验收门禁")
    result.add_argument("--no-memory", action="store_true", help="关闭长期记忆及相关辅助模型调用")
    result.add_argument("--web", action="store_true", help="启用配置的 MiMo/Tavily 搜索与本地网页读取（可能消耗额度/费用）")
    mode = result.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="离线演示工作流，不调用真实模型")
    mode.add_argument("--resume", action="store_true", help="恢复当前目录最近一次离线演示（命中 journal 缓存）")
    mode.add_argument("--usage", nargs="?", const="today", choices=("today", "all"),
                      help="离线查询用量账本，不读取模型配置或创建 API 客户端")
    mode.add_argument("--trace-history", nargs="*", metavar="查询条件",
                      help="离线查询执行记录，可传 list、轮次 ID 和步骤")
    mode.add_argument("--sessions", nargs="+", metavar="操作",
                      help="管理会话：list、new、continue、open、history、trace、rename-session、rename-workspace")
    mode.add_argument("--memory", nargs="+", metavar="操作",
                      help=f"本地管理工作区记忆。{MEMORY_OFFLINE_USAGE}")
    result.add_argument("--status", choices=MEMORY_STATUSES, help="按状态筛选记忆，仅用于 --memory list")
    result.add_argument("--trace-failed", action="store_true", help="只看失败步骤，与 --trace-history 一起使用")
    result.add_argument("--trace", choices=("on", "off"), default="on", help="开启或关闭实时执行追踪与本地保存")
    result.add_argument("--trace-payloads", action="store_true", help="显式保存脱敏后的本地模型请求诊断")
    result.add_argument("--details", action="store_true", help="显示用量请求明细，与 --usage 一起使用")
    result.add_argument("--version", action="version", version=__version__)
    return result


def offline_demo(workspace: Path, resume: bool) -> int:
    from .mechanisms.workflow import WorkflowRuntime, MockAgentRunner
    from .mechanisms.workflow.samples import DEMO_CHANGES
    runtime = WorkflowRuntime(workspace.resolve() / ".runtime" / "demo", runner_factory=MockAgentRunner)
    run_id = runtime.read_last_run() if resume else None
    if resume and not run_id:
        print("没有可恢复的离线演示，请先执行 --demo。", file=sys.stderr)
        return 2
    out = asyncio.run(runtime.run_workflow("review-changes", args={"budget": None, "changes": DEMO_CHANGES}, resume_from_run_id=run_id))
    task, usage = out["task"], out["task"]["usage"]
    print(f"OFFLINE DEMO: status={task['status']} agents={usage['agents']} tokens={usage['tokens']}")
    print(f"run_id={task['runId']}\nartifacts={runtime.store}")
    return 0 if task["status"] == "completed" else 1


def print_result(result, *, render_reply=False):
    text = result.text if result.display_text is None else result.display_text
    if text:
        final_reply = result.final_text if render_reply else None
        if (final_reply and (text == final_reply or text.endswith("\n\n" + final_reply))
                and sys.stdin.isatty() and sys.stdout.isatty()):
            from .infrastructure.reply_display import print_reply

            prefix = text.removesuffix(final_reply)
            if prefix:
                print(prefix, end="")
            print_reply(final_reply)
        else:
            print(text)
    if result.status not in {"allow", "status", "idle", "cleared"}:
        print(f"[{result.status}] {result.reason}")


def warn_keep_reasoning(settings):
    if settings.protocol == "openai" and not settings.keep_reasoning:
        print("提示：openai 协议下关闭 LLM_KEEP_REASONING 时，带工具的请求可能被服务端拒绝（如 DeepSeek 返回 400）。",
              file=sys.stderr)


def launch_settings(args, workspace, storage, model_alias=None):
    if model_alias is None:
        settings = Settings.load(workspace, args.env_file)
    else:
        from .model_profiles import resolve_model_settings
        settings = resolve_model_settings(storage.home, model_alias, workspace, args.env_file)
    if args.max_turns is not None:
        settings = replace(settings, max_turns=args.max_turns)
    if args.no_memory:
        settings = replace(settings, enable_memory=False)
    if args.web:
        settings = replace(settings, enable_web=True)
    if args.verify:
        settings = replace(settings, require_verification=True)
    if args.trace_payloads:
        settings = replace(settings, trace_payloads=True)
    settings.validate()
    if model_alias is not None and settings.enable_web:
        from .mechanisms.web.service import validate_search_credentials
        try:
            validate_search_credentials(settings)
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
    return settings


def run_live(args, workspace, storage, target=None):
    from .session import AgentSession

    terminal = None
    if args.tui:
        from .infrastructure.tui import TerminalApp
        terminal = TerminalApp(clipboard_ctrl_v=args.tui_clipboard_ctrl_v)
    command = args.prompt.split(maxsplit=1)[:1] if args.prompt else []
    if command in (["/model"], ["/attach"]):
        raise ConfigError(f"{command[0]} 是交互命令，请先进入终端会话。")
    alias = target.model_alias(args.model, args.env_file) if target is not None else args.model
    settings = launch_settings(args, workspace, storage, alias)
    warn_keep_reasoning(settings)
    trace_enabled = args.trace == "on"
    lease = target.acquire(settings, alias) if target is not None else nullcontext()

    def build_session(config, writer):
        return AgentSession(config, trace_enabled=trace_enabled, trace_display=trace_enabled,
                            trace_actions=not args.prompt, storage=storage, managed_writer=writer,
                            console=terminal.new_console() if terminal is not None else None)

    with ExitStack() as resources:
        writer = resources.enter_context(lease)
        session = resources.enter_context(build_session(settings, writer))
        if args.prompt:
            result = session.submit(args.prompt)
            print_result(result)
            while True:
                event = session.poll_events()
                if event:
                    result = event
                    print_result(event)
                if event is None and not session.has_running_work():
                    break
                if event is None and session.needs_input():
                    print("[needs_input] 队友等待计划审批，请使用交互模式继续协作。")
                    return 1
                time.sleep(0.1)
            return 0 if result.status in {"allow", "achieved", "status", "cleared"} else 1
        from .model_cli import ActiveSession
        active = ActiveSession(session, resources.pop_all(), alias)
        def load_settings(name):
            return launch_settings(args, workspace, storage, name)
        if terminal is not None:
            return terminal.run_chat(active, lambda: _interactive(
                active, storage, load_settings, build_session, channel=terminal.channel,
            ))
        return _interactive(active, storage, load_settings, build_session)


def _start_session_events(session, *, paused=False):
    console = session.components.console

    def show_event(result):
        text = result.text if result.display_text is None else result.display_text
        console.print((text + "\n" if text else "") +
                      (f"[{result.status}] {result.reason}" if result.status != "allow" else ""))

    session.start_events(show_event, paused=paused)


def _show_session(active, output=print):
    from .mechanisms.permissions import FULL_ACCESS

    session = active.session
    settings = session.components.settings
    session.components.console.active = True
    output(f"Python Agent {__version__} | workspace={settings.workspace}")
    if active.profile_name is not None:
        output(f"模型 {active.profile_name} | {settings.model}")
    if session.conversation is not None:
        meta = session.conversation
        output(f"会话 {meta.id} | {meta.name or '未命名会话'}")
    if session.components.permissions.mode == FULL_ACCESS:
        output("审批方式 · full-access（全局，Shell 和 MCP 免审批）")
    if settings.enable_web:
        output(f"联网工具已启用 | 搜索后端={settings.web_search_provider}")
    _start_session_events(session)


def _interactive(active, storage, load_settings, build_session, *, channel=None):
    from .attachment_cli import AttachmentDraft, confirm_missing_for_turn
    from .context_cli import handle_context_command
    from .memory_cli import handle_memory_command
    from .mechanisms.goals import GoalError
    from .model_cli import handle_model_command
    from .permissions_cli import handle_permissions_command
    from .mechanisms.attachments import AttachmentError, PreparedAttachment

    draft = AttachmentDraft()

    @contextmanager
    def build_successor(settings, writer):
        with build_session(settings, writer) as successor:
            _start_session_events(successor, paused=True)
            yield successor

    def output(text):
        if channel is None:
            print(text)
        else:
            active.session.components.console.print(text)

    def show_session():
        if channel is not None:
            channel.activate(active.session)
        _show_session(active, output)
        draft.announce(active.session)

    try:
        show_session()
        output("输入 /help 查看命令，/permissions 选择审批方式，/quit 退出。")
        while True:
            try:
                query = active.session.components.console.ask()
            except (EOFError, KeyboardInterrupt):
                if channel is None:
                    print()
                break
            if isinstance(query, PreparedAttachment):
                try:
                    draft.add(query, active.session)
                except AttachmentError as exc:
                    output(str(exc))
                continue
            parts = query.split(maxsplit=1)
            if query.lower().strip() in {"/quit", "quit", "exit", "q"}:
                break
            if parts and parts[0] == "/attach":
                try:
                    draft.handle(query, active.session)
                except (AttachmentError, StorageError) as exc:
                    output(str(exc))
                continue
            if parts and parts[0] == "/permissions":
                components = active.session.components
                handle_permissions_command(query, components.permissions, components.console)
                continue
            if parts and parts[0] in {"/model", "/context"}:
                if parts[0] == "/model":
                    successor = handle_model_command(query, active, storage, load_settings, build_successor)
                else:
                    successor = handle_context_command(query, active, storage, build_successor)
                if successor is not None:
                    previous, active = active, successor
                    try:
                        previous.close()
                    except Exception as exc:
                        message = f"原会话资源关闭异常：{type(exc).__name__}。继续进入已保存的新会话。"
                        if channel is None:
                            print(message, file=sys.stderr)
                        else:
                            previous.session.components.console.print(message)
                    show_session()
                continue
            if parts and parts[0] == "/memory":
                components = active.session.components
                handle_memory_command(query, components.memory_store, storage.workspace, components.console)
                continue
            try:
                session = active.session
                console = session.components.console
                ordinary = bool(parts) and not parts[0].startswith("/")
                if not parts and draft.items:
                    output("请填写要随附件发送的问题。")
                    continue
                options = {}
                if ordinary:
                    skipped = confirm_missing_for_turn(session)
                    if skipped is None:
                        output("已取消发送。")
                        if channel is not None:
                            console.restore_draft(query)
                        continue
                    if draft.items:
                        options["attachments"] = tuple(draft.items)
                    if skipped:
                        options["skip_missing"] = skipped
                if channel is None:
                    print_result(session.submit(query, **options), render_reply=True)
                else:
                    console.begin_query(query, include_attachments=bool(options.get("attachments")))
                    with console.foreground():
                        result = session.submit(query, **options)
                    console.show_result(result)
                if ordinary and draft.items:
                    if session.last_submission_completed:
                        draft.items.clear()
                        if channel is not None:
                            draft.announce(session)
                    elif channel is not None:
                        console.restore_draft(query)
            except (AttachmentError, EOFError) as exc:
                output(str(exc) or "已取消发送。")
                if channel is not None and draft.items:
                    active.session.components.console.restore_draft(query)
            except KeyboardInterrupt:
                if not draft.items:
                    raise
                output("已中断发送，附件仍在草稿。")
                if channel is not None:
                    active.session.components.console.restore_draft(query)
            except GoalError as exc:
                output(f"目标格式错误：{exc}")
    finally:
        active.close()
    return 0


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.tui_clipboard_ctrl_v and not args.tui:
            raise ConfigError("--tui-clipboard-ctrl-v 需要与 --tui 一起使用。")
        if args.tui:
            if (args.prompt or args.demo or args.resume or args.memory is not None or args.usage
                    or args.trace_history is not None
                    or (args.sessions and args.sessions[0] not in {"new", "open", "continue"})):
                raise ConfigError("--tui 仅用于交互聊天，支持 --sessions new、open 和 continue。")
            from importlib.util import find_spec
            if find_spec("textual") is None:
                raise ConfigError("--tui 需要可选依赖，请运行 uv sync --extra tui 或安装 python-agent[tui]。")
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise ConfigError("--tui 需要交互终端，请在终端中直接启动。")
        command = args.prompt.split(maxsplit=1)[:1] if args.prompt else []
        if command == ["/context"]:
            raise ConfigError(CONTEXT_INTERACTIVE_ONLY)
        if command == ["/permissions"]:
            raise ConfigError(PERMISSIONS_INTERACTIVE_ONLY)
        if command == ["/memory"]:
            raise ConfigError("/memory 是交互命令。离线查询请使用 --memory list 或 --memory show。")
        if args.status is not None and args.memory != ["list"]:
            raise ConfigError("--status 仅用于 --memory list。")
        if args.trace_failed and args.trace_history is None:
            raise ConfigError("--trace-failed 需要与 --trace-history 一起使用")
        if args.sessions is not None:
            from .session_cli import resolve_command
            home = resolve_agent_home(args.agent_home)
            target = resolve_command(home, args)
            if target is None:
                return 0
            return run_live(args, target.workspace, WorkspaceStorage(home, target.workspace), target)
        workspace = args.workspace if args.workspace is not None else Path.cwd()
        if not workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{workspace}")
        if args.demo or args.resume:
            if args.prompt:
                raise ConfigError("离线演示模式不接受真实任务 prompt")
            return offline_demo(workspace, args.resume)
        storage = WorkspaceStorage(resolve_agent_home(args.agent_home), workspace)
        if args.memory is not None:
            if args.prompt:
                raise ConfigError("--memory 不接受任务 prompt。")
            return run_offline_memory(args.memory, args.status, storage)
        if args.trace_history is not None:
            from .mechanisms.trace.history import TraceHistory
            from .mechanisms.trace.store import TraceStore
            from .mechanisms.usage import UsageService, UsageStore
            filters = ["--failed"] if args.trace_failed else []
            try:
                trace = TraceStore(workspace, storage=storage)
                usage = UsageService(UsageStore(workspace, storage=storage))
                print(TraceHistory(trace, usage).query(args.trace_history + filters))
            except ValueError as exc:
                raise ConfigError(str(exc)) from None
            return 0
        if args.usage:
            if args.prompt:
                raise ConfigError("--usage 查询不接受任务 prompt")
            from .mechanisms.usage import UsageService, UsageStore
            print(UsageService(UsageStore(workspace, storage=storage)).report(args.usage, args.details))
            return 0
        return run_live(args, workspace, storage)
    except (ConfigError, StorageError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断；已保存的任务和工作流产物保留。", file=sys.stderr)
        return 130
    except Exception as exc:
        # Provider errors can contain request metadata: display the class only.
        print(f"执行失败：{type(exc).__name__}。请检查配置、网络及工作流产物。", file=sys.stderr)
        return 1

