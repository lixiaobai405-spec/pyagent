"""进程内模拟 MCP 工具发现；不连接真实服务、不部署。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.core.models import ToolCall
from python_agent.infrastructure.console import ConsoleBroker
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.mcp import MCPManager
from python_agent.mechanisms.permissions import PermissionPolicy
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry


def main():
    with TemporaryDirectory(prefix="agent-mcp-") as directory:
        registry = ToolRegistry()
        permissions = PermissionPolicy(Workspace(Path(directory)), ConsoleBroker(reader=lambda prompt: "n"))
        manager = MCPManager(registry, permissions)
        hooks = HookRegistry()
        hooks.register("PreToolUse", permissions.check)
        executor = ToolExecutor(registry, hooks)
        print("DEMO ONLY:", manager.connect("docs"))
        print(executor.execute(ToolCall("search", "mcp__docs__search", {"query": "tools"})))
        print(manager.connect("deploy"))
        denied = executor.execute(ToolCall("deploy", "mcp__deploy__trigger", {"service": "demo"}))
        assert denied == "Permission denied by user"
        print(denied)
        print("All data was simulated; no deployment occurred.")


if __name__ == "__main__":
    main()
