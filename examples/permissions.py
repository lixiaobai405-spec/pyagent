"""用模拟 Shell 演示工具审批及前台执行、后台派发免审批。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from python_agent.core.models import ToolCall
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.infrastructure.console import ConsoleBroker
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.permissions import GlobalFullAccess, PermissionPolicy
from python_agent.tools.base import Tool, object_schema
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.files import FileTools
from python_agent.tools.registry import ToolRegistry


def main():
    with TemporaryDirectory(prefix="agent-permissions-") as directory:
        root = Path(directory)
        project = root / "project"
        project.mkdir()
        outside = root / "outside.txt"
        outside.write_text("外部文件", encoding="utf-8")
        workspace = Workspace(project)
        home = AgentHome(root / "user-data")
        policy = PermissionPolicy(workspace, ConsoleBroker(reader=lambda prompt: "n"),
                                  full_access=GlobalFullAccess(home))
        tools = FileTools(workspace, full_access=policy.allows_full_access).tools()
        tools.append(Tool("bash", "Simulated Shell", object_schema(), lambda command: "模拟执行完成"))
        tools.append(Tool("mcp__demo__write", "Simulated MCP", object_schema(), lambda: "模拟 MCP 执行完成"))
        executor = ToolExecutor(ToolRegistry(tools), HookRegistry(), permissions=policy)
        assert executor.execute(ToolCall("read", "read_file", {"path": str(outside)})) == "外部文件"
        write = ToolCall("outside", "write_file", {"path": str(outside), "content": "更新后的内容"})
        for call in [
            write,
            ToolCall("denied", "bash", {"command": "shutdown"}),
            ToolCall("confirm", "bash", {"command": "Write-Output demo"}),
        ]:
            result = executor.execute(call)
            assert result.startswith("Permission denied")
            print(result)
        policy.set_mode("no-prompt")
        result = executor.execute(ToolCall("foreground", "bash", {"command": "echo demo"}), foreground=True)
        assert result == "模拟执行完成"
        print(f"no-prompt · {result}")
        background = ToolCall("background", "bash", {"command": "echo demo", "run_in_background": True})
        assert policy.check(background, foreground=True) is None
        print("no-prompt · 允许派发后台命令")

        results = []
        worker = Thread(target=lambda: results.append(policy.check(background, foreground=True)))
        worker.start()
        worker.join()
        assert results == [None]
        print("no-prompt · 主会话事件线程沿用免审批")

        peer = PermissionPolicy(workspace, ConsoleBroker(), full_access=GlobalFullAccess(home))
        policy.set_mode("full-access")
        assert peer.mode == "full-access"
        assert executor.execute(write).startswith("Wrote")
        assert outside.read_text(encoding="utf-8") == "更新后的内容"
        assert executor.execute(ToolCall("mcp", "mcp__demo__write", {})) == "模拟 MCP 执行完成"
        peer.set_mode("ask")
        assert policy.mode == "no-prompt" and executor.execute(write).startswith("Permission denied")
        print("full-access · 跨会话生效，工作区外写入和模拟 MCP 通过，已全局关闭")


if __name__ == "__main__":
    main()
