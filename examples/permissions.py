"""拒绝越界路径与命令；演示审批但不执行 Shell。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.core.models import ToolCall
from python_agent.infrastructure.console import ConsoleBroker
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.permissions import PermissionPolicy
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.files import FileTools
from python_agent.tools.registry import ToolRegistry


def main():
    with TemporaryDirectory(prefix="agent-permissions-") as directory:
        workspace = Workspace(Path(directory))
        policy = PermissionPolicy(workspace, ConsoleBroker(reader=lambda prompt: "n"))
        hooks = HookRegistry()
        hooks.register("PreToolUse", policy.check)
        executor = ToolExecutor(ToolRegistry(FileTools(workspace).tools()), hooks)
        for call in [
            ToolCall("outside", "read_file", {"path": "../outside.txt"}),
            ToolCall("denied", "bash", {"command": "shutdown"}),
            ToolCall("confirm", "bash", {"command": "Write-Output demo"}),
        ]:
            result = executor.execute(call)
            assert result.startswith("Permission denied")
            print(result)
        print("No shell command was executed.")


if __name__ == "__main__":
    main()
