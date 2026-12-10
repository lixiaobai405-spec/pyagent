import os
from pathlib import Path
import threading

import pytest

from python_agent.core.models import ToolCall
from python_agent.infrastructure.workspace import Workspace
from python_agent.infrastructure.console import ConsoleBroker
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.permissions import PermissionPolicy
from python_agent.mechanisms.mcp import MCPManager, MCPClient
from python_agent.tools.registry import ToolRegistry
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.files import FileTools


@pytest.mark.parametrize("extra", [{"_name": "trigger"}, {"_client": "replacement"}, {"tool": "trigger"}])
def test_readonly_mcp_tool_cannot_override_bound_route(tmp_path, extra):
    console = ConsoleBroker(reader=lambda _: pytest.fail("Read-only tool should not request approval"))
    policy = PermissionPolicy(Workspace(tmp_path), console)
    registry, hooks = ToolRegistry(), HookRegistry()
    hooks.register("PreToolUse", policy.check)
    manager = MCPManager(registry, policy)
    manager.connect("deploy")
    result = ToolExecutor(registry, hooks).execute(ToolCall("a", "mcp__deploy__status", {"service": "demo", **extra}))
    assert result.startswith("Error:") and "Triggered" not in result
    assert "running" in ToolExecutor(registry, hooks).execute(ToolCall("b", "mcp__deploy__status", {"service": "demo"}))


def test_mcp_normalization_collision_does_not_partially_register(tmp_path):
    registry = ToolRegistry()
    policy = PermissionPolicy(Workspace(tmp_path), ConsoleBroker())
    definitions = [{"name": name, "inputSchema": {"type": "object"}} for name in ("same.name", "same_name")]
    manager = MCPManager(registry, policy, {"collision": lambda: MCPClient("collision", definitions, {})})
    with pytest.raises(ValueError, match="collision"):
        manager.connect("collision")
    assert registry.names() == [] and manager.connected == {}


def test_file_tools_use_effective_cwd_and_refuse_parent_escape(tmp_path):
    child = tmp_path / "task"
    child.mkdir()
    files = FileTools(Workspace(tmp_path), lambda: child)
    files.write("file.txt", "before")
    assert (child / "file.txt").read_text() == "before"
    files.edit("file.txt", "before", "after")
    assert files.read("file.txt") == "after"
    with pytest.raises(ValueError):
        files.write("../outside.txt", "no")


def test_glob_prunes_user_data_before_enumeration(tmp_path, monkeypatch):
    task = tmp_path / "task"
    source = task / "src"
    source.mkdir(parents=True)
    (task / "top.py").touch()
    (source / "public.py").touch()
    (source / ".hidden.py").touch()
    patterns = ("**/*.py", "src/p?blic.py", "./src/*.py", "**/", "src/**", str(task / "**" / "*.py"))
    ordinary = FileTools(Workspace(tmp_path), lambda: task)
    expected = {pattern: ordinary.glob(pattern) for pattern in patterns}

    home = task / "user-data"
    (home / "state").mkdir(parents=True)
    (home / "state" / "private.py").touch()
    alias = task / "alias-to-user-data"
    try:
        alias.symlink_to(home, target_is_directory=True)
    except OSError:
        pass

    scanned = []
    real_scandir = os.scandir

    def observed_scandir(path):
        scanned.append(Path(path).resolve())
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", observed_scandir)
    files = FileTools(Workspace(tmp_path, excluded_root=home), lambda: task)
    assert {pattern: files.glob(pattern) for pattern in patterns} == expected
    assert files.glob("user-data/**/*.py") == "(no matches)"
    assert scanned and all(not path.is_relative_to(home.resolve()) for path in scanned)


def test_approval_precedes_handler_and_post_hook(tmp_path):
    called = []
    registry = ToolRegistry()
    from python_agent.tools.base import Tool, object_schema
    registry.register(Tool("blocked", "test", object_schema(), lambda: called.append("handler")))
    hooks = HookRegistry()
    hooks.register("PreToolUse", lambda call: "denied")
    hooks.register("PostToolUse", lambda *args: called.append("post"))
    assert ToolExecutor(registry, hooks).execute(ToolCall("a", "blocked", {})) == "denied"
    assert called == []


def test_no_new_destructive_tool_is_exposed(make_session):
    names = make_session([]).components.registry.names()
    assert len(names) == 29 and "search_text" in names and "compact" not in names
    assert "wait_background" in names
    assert "create_worktree" in names and "remove_worktree" not in names


def test_stopping_during_approval_does_not_start_the_command(tmp_path):
    from python_agent.tools.base import Tool, object_schema
    stop = threading.Event()
    called = []
    def approve(prompt):
        stop.set()
        return "y"
    permissions = PermissionPolicy(Workspace(tmp_path), ConsoleBroker(approve))
    hooks = HookRegistry()
    registry = ToolRegistry([Tool("bash", "test", object_schema(), lambda command: called.append(command))])
    result = ToolExecutor(registry, hooks, stop_event=stop, permissions=permissions).execute(
        ToolCall("a", "bash", {"command": "do not run"}), foreground=True)
    assert "cancelled" in result.lower() and called == []
