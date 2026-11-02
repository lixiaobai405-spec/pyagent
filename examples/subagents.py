"""独立子对话使用同一工具执行器；模型响应完全离线。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel, tool_response
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.subagents import SubagentRunner
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.files import FileTools
from python_agent.tools.registry import ToolRegistry


def main():
    with TemporaryDirectory(prefix="agent-subagent-") as directory:
        workspace = Workspace(Path(directory))
        workspace.resolve("evidence.txt").write_text("offline evidence", encoding="utf-8")
        registry = ToolRegistry(FileTools(workspace).tools())
        model = FakeModel([tool_response("read_file", {"path": "evidence.txt"}), "已读取 evidence.txt：offline evidence。"])
        runner = SubagentRunner(model, registry, ToolExecutor(registry, HookRegistry()), workspace)
        print(runner.run("读取 evidence.txt 并返回证据摘要"))
        assert len(model.calls) == 2
        result = model.calls[1]["messages"][-1]["content"][0]
        assert result["tool_use_id"] == "call-1" and result["content"] == "offline evidence"


if __name__ == "__main__":
    main()
