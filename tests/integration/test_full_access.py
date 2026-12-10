import subprocess
import sys

from conftest import FakeClient
from python_agent.config import Settings
from python_agent.core.models import ToolCall
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.permissions_cli import handle_permissions_command
from python_agent.session import AgentSession
from python_agent.tools.base import Tool, object_schema


def test_full_access_applies_to_open_sessions_and_new_processes(tmp_path):
    home = AgentHome(tmp_path / "user-data")
    other = AgentHome(tmp_path / "other-home")
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    target = right / "reference.txt"
    target.write_text("outside marker", encoding="utf-8")

    def open_session(root, data=home):
        return AgentSession(Settings(workspace=root, model="offline", enable_memory=False),
                            client=FakeClient([]), storage=WorkspaceStorage(data, root))

    def process_mode():
        result = subprocess.run(
            [sys.executable, "-c",
             "from pathlib import Path; import sys; "
             "from python_agent.infrastructure.agent_home import AgentHome; "
             "from python_agent.mechanisms.permissions import GlobalFullAccess; "
             "print(GlobalFullAccess(AgentHome(Path(sys.argv[1]))).enabled())",
             str(home.root)],
            capture_output=True, text=True, check=True,
        )
        return result.stdout.strip()

    read = ToolCall("read", "read_file", {"path": str(target)})
    write = ToolCall("write", "write_file", {"path": str(target), "content": "created by agent"})
    shell_target = left / "shell-result.txt"
    shell = ToolCall("shell", "bash", {"command": sys.executable, "arguments": [
        "-c", "from pathlib import Path; import sys; Path(sys.argv[1]).write_text('shell ok')", str(shell_target),
    ]})
    mcp = ToolCall("mcp", "mcp__demo__change", {"value": "offline"})

    with open_session(left) as a, open_session(right) as b, open_session(right, other) as isolated:
        first, second = a.components, b.components
        assert first.executor.execute(read) == "outside marker"
        search = ToolCall("search", "search_text", {"path": str(right), "query": "outside marker"})
        assert first.executor.execute(search) == f"{target.as_posix()}:1:outside marker"
        assert first.executor.execute(ToolCall("glob", "glob", {"pattern": str(right / "*.txt")})) == str(target)
        assert "outside the workspace" in first.executor.execute(write)
        original_modes = (first.permissions.mode, second.permissions.mode)
        assert original_modes == ("ask", "ask")
        second.registry.register(Tool("mcp__demo__change", "simulated MCP", object_schema(),
                                      lambda value: f"MCP {value}"))
        prompts = []
        second.console.reader = lambda prompt: prompts.append(prompt) or "n"
        assert "Permission denied" in second.executor.execute(mcp, foreground=True)
        assert prompts
        prompts.clear()
        assert second.permissions.check(shell, foreground=False) is not None
        assert not shell_target.exists()

        handle_permissions_command("/permissions full-access", first.permissions, first.console)
        assert (first.permissions.mode, second.permissions.mode, isolated.components.permissions.mode) == (
            "full-access", "full-access", "ask",
        )
        assert process_mode() == "True"
        assert first.executor.execute(write).startswith("Wrote")
        assert target.read_text(encoding="utf-8") == "created by agent"
        edit = ToolCall("edit", "edit_file", {"path": str(target), "old_text": "created", "new_text": "edited"})
        assert first.executor.execute(edit).startswith("Edited")
        assert target.read_text(encoding="utf-8") == "edited by agent"
        assert second.executor.execute(mcp, foreground=False) == "MCP offline"
        second.executor.execute(shell, foreground=False)
        assert shell_target.read_text() == "shell ok"
        assert second.permissions.check(ToolCall("argv", "bash", {"command": 42})) is not None
        assert not prompts
        with open_session(left) as reopened:
            assert reopened.components.permissions.mode == "full-access"

        handle_permissions_command("/permissions ask", second.permissions, second.console)
        assert process_mode() == "False"
        assert first.permissions.mode == second.permissions.mode == "ask"
        assert "outside the workspace" in first.executor.execute(write)
        assert "Permission denied" in second.executor.execute(mcp, foreground=True)


def test_corrupt_full_access_preference_keeps_normal_approval(tmp_path):
    home = AgentHome(tmp_path / "user-data")
    home.root.mkdir()
    preference = home.root / "permissions.json"
    preference.write_text('{"schema_version":1,"full_access":"true"}', encoding="utf-8")
    root = tmp_path / "workspace"
    root.mkdir()
    with AgentSession(Settings(workspace=root, model="offline", enable_memory=False),
                      client=FakeClient([]), storage=WorkspaceStorage(home, root)) as session:
        assert session.components.permissions.mode == "ask"
