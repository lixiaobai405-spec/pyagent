from dataclasses import replace
from unittest.mock import Mock

import pytest

from python_agent.core.models import ToolCall
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.tools.base import Tool, object_schema
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry
from python_agent.tools.search import search_text_tool
from python_agent.tools.shell import ShellRunner


@pytest.mark.parametrize(("arguments", "expected"), [
    ([], "tool input must be an object"),
    ({}, "missing required field: command"),
    ({"command": 23}, "command: expected string"),
    ({"command": "echo test", "run_in_background": "true"}, "run_in_background: expected boolean"),
    ({"command": "echo test", "workdir": "src"}, "allowed fields: command, run_in_background"),
    ({"command": "echo test", "run_in_background": True, "description": "search"},
     "allowed fields: command, run_in_background"),
])
def test_invalid_shell_arguments_do_not_reach_any_execution_path(tmp_path, arguments, expected):
    handler = Mock()
    tool = replace(ShellRunner(tmp_path).tool(), handler=handler)
    permissions = Mock(mode="rules")
    bind_shell, background, hooks = Mock(), Mock(), Mock()
    executor = ToolExecutor(ToolRegistry([tool]), hooks, background,
                            permissions=permissions, bind_shell=bind_shell)

    assert tool.schema()["input_schema"]["additionalProperties"] is False
    result = executor.execute(ToolCall("invalid", "bash", arguments), foreground=True)

    assert result.startswith("Error:") and expected in result
    assert not any(mock.mock_calls for mock in (permissions, bind_shell, hooks, background, handler))


@pytest.mark.parametrize(("arguments", "expected"), [
    ({}, "missing required field: query"),
    ({"query": ""}, "query: Non-empty single-line text"),
    ({"query": "needle\n"}, "query: Non-empty single-line text"),
    ({"query": "needle", "path": []}, "path: expected string"),
    ({"query": "needle", "path": "src\nother"}, "path: Relative or absolute file or directory"),
    ({"query": "needle", "path": ""}, "path: Relative or absolute file or directory"),
    ({"query": "needle", "path": r"C:src"}, "path: Relative or absolute file or directory"),
    ({"query": "needle", "include": ""}, "include: expected at least 1 character(s)"),
    ({"query": "needle", "limit": True}, "limit: expected integer"),
    ({"query": "needle", "limit": 0}, "limit: expected a value of at least 1"),
    ({"query": "needle", "limit": 201}, "limit: expected a value of at most 200"),
    ({"query": "needle", "regex": True}, "allowed fields: query, path, include, limit"),
])
def test_search_text_contract_rejects_invalid_arguments_before_dispatch(arguments, expected):
    handler, hooks, permissions = Mock(), Mock(), Mock()
    tool = search_text_tool(handler)
    executor = ToolExecutor(ToolRegistry([tool]), hooks, permissions=permissions)

    assert tool.schema()["input_schema"]["additionalProperties"] is False
    result = executor.execute(ToolCall("invalid", "search_text", arguments), foreground=True)

    assert result.startswith("Error:") and expected in result
    assert not any(mock.mock_calls for mock in (permissions, hooks, handler))


@pytest.mark.parametrize("arguments", [
    {"query": "needle"},
    {"query": "findByLastNameStartingWith", "path": "./src/main", "include": "*.java", "limit": 200},
])
def test_search_text_accepts_valid_arguments_for_the_registered_handler(arguments):
    handler = Mock(return_value="src/Owner.java:42:needle")
    executor = ToolExecutor(ToolRegistry([search_text_tool(handler)]), HookRegistry())

    assert executor.execute(ToolCall("valid", "search_text", arguments)) == "src/Owner.java:42:needle"
    handler.assert_called_once_with(**arguments)


def test_replacing_a_tool_during_approval_does_not_execute_the_new_handler():
    old_handler, new_handler = Mock(), Mock()
    tool = Tool("mcp__test__query", "Test tool", object_schema(), old_handler)
    registry = ToolRegistry([tool])

    def approve(_call, **_options):
        registry.unregister(tool.name)
        registry.register(replace(tool, handler=new_handler))

    executor = ToolExecutor(registry, HookRegistry(), permissions=Mock(check=approve))

    assert "changed before execution" in executor.execute(ToolCall("a", tool.name, {}))
    old_handler.assert_not_called()
    new_handler.assert_not_called()
