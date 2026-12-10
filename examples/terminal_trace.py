"""离线演示实时命令输出与带北京时间的历史详情。"""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from python_agent.config import Settings
from python_agent.core.models import ModelResponse
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.trace.runtime import format_round_elapsed
from python_agent.session import AgentSession


class DemoModel:
    def __init__(self):
        self.calls = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        if self.calls == 1:
            command = ("Write-Output 'checking'; Start-Sleep -Milliseconds 600; Write-Output 'done'"
                       if os.name == "nt" else "printf 'checking\\n'; sleep 1; printf 'done\\n'")
            return ModelResponse([
                {"type": "text", "text": "我会读取示例文件，再运行一个短命令。"},
                {"type": "tool_use", "id": "read-1", "name": "read_file", "input": {"path": "demo.txt"}},
                {"type": "tool_use", "id": "shell-1", "name": "bash", "input": {"command": command}},
            ], "tool_use")
        return ModelResponse([{"type": "text", "text": "离线演示完成。"}])


def demo_tui(settings, storage):
    from contextlib import ExitStack

    from python_agent.cli import _interactive
    from python_agent.infrastructure.tui import TerminalApp
    from python_agent.model_cli import ActiveSession

    terminal = TerminalApp()

    def build(config, writer):
        return AgentSession(config, model=DemoModel(), trace_enabled=True, trace_display=True,
                            trace_actions=True, storage=storage, managed_writer=writer,
                            console=terminal.new_console())

    with ExitStack() as resources:
        session = resources.enter_context(build(settings, None))
        active = ActiveSession(session, resources.pop_all(), None)
        return terminal.run_chat(active, lambda: _interactive(
            active, storage, lambda _: settings, build, channel=terminal.channel,
        ))


def main():
    with TemporaryDirectory(prefix="python-agent-trace-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(home, workspace)
        (workspace / "demo.txt").write_text("sample\n", encoding="utf-8")
        settings = Settings(workspace=workspace, model="offline-demo", enable_memory=False)
        if "--tui" in sys.argv[1:]:
            return demo_tui(settings, storage)
        with AgentSession(settings, model=DemoModel(), trace_enabled=True,
                          trace_display=True, trace_actions=True, storage=storage) as session:
            session.components.console.reader = lambda prompt: "yes"
            result = session.submit("演示工具调用和命令输出")
            print(result.display_text or result.text, flush=True)
            run_id = session.components.trace.latest_id
        durations = " / ".join(format_round_elapsed(value) for value in (13.87, 83, 63.23, 3723.45))
        print(f"轮次耗时示例 · {durations}")
        from python_agent.cli import main as cli_main
        return cli_main(["--workspace", str(workspace), "--agent-home", str(home.root),
                         "--trace-history", run_id, "02"])


if __name__ == "__main__":
    raise SystemExit(main())
