import threading

from python_agent.core.models import ModelResponse
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.subagents import SubagentRunner
from python_agent.tools.files import FileTools
from python_agent.tools.registry import ToolRegistry
from python_agent.tools.executor import ToolExecutor
from examples._support import FakeModel, tool_response


def test_subagent_stop_between_tools_does_not_execute_later_write(tmp_path):
    stop = threading.Event()
    workspace, hooks = Workspace(tmp_path), HookRegistry()
    hooks.register("PostToolUse", lambda *args: stop.set())
    registry = ToolRegistry(FileTools(workspace).tools())
    calls = tool_response("write_file", {"path": "first.txt", "content": "first"}, "a").content
    calls += tool_response("write_file", {"path": "second.txt", "content": "bad"}, "b").content
    model = FakeModel([ModelResponse(calls, "tool_use")])
    runner = SubagentRunner(model, registry, ToolExecutor(registry, hooks), workspace, stop_event=stop)
    assert "stopped" in runner.run("write two files").lower()
    assert (tmp_path / "first.txt").exists() and not (tmp_path / "second.txt").exists()
