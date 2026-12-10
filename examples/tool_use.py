"""工具描述、注册、调用与文件边界；只操作临时目录。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.core.models import ToolCall
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.files import FileTools
from python_agent.tools.registry import ToolRegistry
from python_agent.tools.search import TextSearch
from python_agent.tools.shell import ShellRunner


def main():
    with TemporaryDirectory(prefix="agent-tools-") as directory:
        workspace = Workspace(Path(directory))
        registry = ToolRegistry([
            *FileTools(workspace).tools(), TextSearch(workspace).tool(), ShellRunner(workspace.root).tool(),
        ])
        executor = ToolExecutor(registry, HookRegistry())
        print("Available:", ", ".join(item["name"] for item in registry.schemas()))
        print(executor.execute(ToolCall("write-1", "write_file", {"path": "note.txt", "content": "Hello, tools!"})))
        print(executor.execute(ToolCall("read-1", "read_file", {"path": "note.txt"})))
        print(executor.execute(ToolCall("edit-1", "edit_file", {"path": "note.txt", "old_text": "Hello", "new_text": "你好"})))
        assert workspace.resolve("note.txt").read_text(encoding="utf-8") == "你好, tools!"
        matches = executor.execute(ToolCall("search-1", "search_text", {"query": "你好", "include": "*.txt"}))
        assert matches == "note.txt:1:你好, tools!"
        print(matches)
        error = executor.execute(ToolCall("shell-1", "bash", {"command": "echo demo", "workdir": "."}))
        assert "allowed fields: command, run_in_background" in error
        print(error)


if __name__ == "__main__":
    main()
