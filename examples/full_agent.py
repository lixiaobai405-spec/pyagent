"""正式组装：技能、清单、模拟 MCP、文件工具与钩子共同工作。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.session import AgentSession


def main():
    with TemporaryDirectory(prefix="agent-full-") as directory:
        root = Path(directory)
        manifest = root / "skills" / "offline-report" / "SKILL.md"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("---\nname: offline-report\ndescription: 生成离线机制报告\n---\n所有模拟结果必须明确标记为演示数据。\n", encoding="utf-8")
        model = FakeModel([
            tool_response("load_skill", {"name": "offline-report"}, "skill-1"),
            tool_response("todo_write", {"todos": [{"content": "生成离线报告", "status": "in_progress"}]}, "todo-1"),
            tool_response("connect_mcp", {"name": "docs"}, "mcp-1"),
            tool_response("mcp__docs__search", {"query": "agent tools"}, "search-1"),
            tool_response("write_file", {"path": "report.md", "content": "# 离线报告\n数据来自进程内模拟 MCP；没有检索真实文档。\n"}, "write-1"),
            tool_response("read_file", {"path": "report.md"}, "read-1"),
            tool_response("todo_write", {"todos": [{"content": "生成离线报告", "status": "completed"}]}, "todo-2"),
            "已写入并回读 report.md，清单已完成；MCP 数据为离线模拟。",
        ])
        settings = Settings(workspace=root, model="demo", enable_memory=False)
        with AgentSession(settings, model=model) as session:
            executed = []
            session.components.hooks.register("PostToolUse", lambda call, output: executed.append(call.name))
            result = session.submit("按 offline-report 技能生成离线报告，明确数据来源并回读验证")
            assert result.status == "allow"
            assert "进程内模拟" in (root / "report.md").read_text(encoding="utf-8")
            assert session.components.todos.items[0]["status"] == "completed"
            assert "mcp__docs__search" in session.components.registry.names()
            assert len(executed) == 7
            print("Status:", result.status)
            print(result.text)
            print("Executed tools:", executed)
            print("No network, real model, deployment, or shell command was used.")


if __name__ == "__main__":
    main()
