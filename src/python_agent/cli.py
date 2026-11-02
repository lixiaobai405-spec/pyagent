"""Command-line entry point. Help and demo never create a live API client."""

import argparse
import asyncio
from pathlib import Path
import sys
import time

from . import __version__
from .config import ConfigError, Settings


def parser():
    result = argparse.ArgumentParser(description="Python Agent：统一工具、任务、记忆、工作流和目标闭环")
    result.add_argument("prompt", nargs="?", help="单次任务；省略时进入交互模式")
    result.add_argument("--workspace", type=Path, default=Path.cwd(), help="工具工作目录（默认当前目录）")
    result.add_argument("--env-file", type=Path, default=Path.cwd() / ".env", help="显式配置文件（默认当前目录的 .env）")
    result.add_argument("--max-turns", type=int, help="覆盖单轮任务的模型调用次数上限")
    result.add_argument("--no-memory", action="store_true", help="关闭长期记忆及相关辅助模型调用")
    mode = result.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="离线演示工作流，不调用真实模型")
    mode.add_argument("--resume", action="store_true", help="恢复当前目录最近一次离线演示（命中 journal 缓存）")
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


def print_result(result):
    if result.text:
        print(result.text)
    if result.status not in {"allow", "status", "idle", "cleared"}:
        print(f"[{result.status}] {result.reason}")


def warn_keep_reasoning(settings):
    if settings.protocol == "openai" and not settings.keep_reasoning:
        print("提示：openai 协议下关闭 LLM_KEEP_REASONING 时，带工具的请求可能被服务端拒绝（如 DeepSeek 返回 400）。",
              file=sys.stderr)


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        if not args.workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{args.workspace}")
        if args.demo or args.resume:
            if args.prompt:
                raise ConfigError("离线演示模式不接受真实任务 prompt")
            return offline_demo(args.workspace, args.resume)
        from dataclasses import replace
        from .mechanisms.goals import GoalError
        from .session import AgentSession
        settings = Settings.load(args.workspace, args.env_file)
        if args.max_turns is not None:
            settings = replace(settings, max_turns=args.max_turns)
        if args.no_memory:
            settings = replace(settings, enable_memory=False)
        settings.validate()
        warn_keep_reasoning(settings)
        with AgentSession(settings) as session:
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
            session.components.console.active = True
            session.start_events(lambda result: session.components.console.print(
                (result.text + "\n" if result.text else "") +
                (f"[{result.status}] {result.reason}" if result.status != "allow" else "")))
            print(f"Python Agent {__version__} | workspace={settings.workspace}")
            print("输入 /help 查看命令，输入 /quit 退出。Shell 操作逐条确认。")
            while True:
                try:
                    query = session.components.console.ask()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
                if query.strip().lower() in {"/quit", "quit", "exit", "q"}:
                    break
                try:
                    print_result(session.submit(query))
                except GoalError as exc:
                    print(f"目标格式错误：{exc}")
        return 0
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断；已保存的任务和工作流产物保留。", file=sys.stderr)
        return 130
    except Exception as exc:
        # Provider errors can contain request metadata: display the class only.
        print(f"执行失败：{type(exc).__name__}。请检查配置、网络及工作流产物。", file=sys.stderr)
        return 1

