"""Run real local stdio MCP with a simulated model and a temporary docs folder."""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.session import AgentSession


def main():
    if importlib.util.find_spec("mcp") is None:
        print("请在项目环境安装可选扩展：uv sync --locked --extra mcp --extra dev")
        return
    tool = "mcp__docs_local__search_docs"
    list_tool = "mcp__docs_local__list_docs"
    with TemporaryDirectory(prefix="agent-local-mcp-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        docs = workspace / "docs"
        docs.mkdir(parents=True)
        (docs / "setup.md").write_text("# Start\nRun the sample configuration guide.\n", encoding="utf-8")
        model = FakeModel([tool_response(list_tool, {}), tool_response(tool, {"query": "configuration"}),
                           "已列出并查询示例文档。"])
        settings = Settings(workspace=workspace, model="offline-demo", enable_memory=False)
        agent_home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(agent_home, workspace)
        with AgentSession(settings, model=FakeModel([]), storage=storage) as first_session:
            saved = first_session.submit("/mcp save docs_local docs")
            assert saved.status == "status", saved.reason
            assert tool not in first_session.components.registry.names()
        with AgentSession(settings, model=model, storage=storage,
                          trace_enabled=True, trace_display=True) as session:
            connected = session.submit("/mcp connect-saved")
            assert (connected.status == "status" and tool in connected.text
                    and list_tool in connected.text), connected.reason
            print(connected.text, flush=True)
            print(session.submit("先列出文档，再查找配置文档。").text, flush=True)
            listing = model.calls[1]["messages"][-1]["content"][0]["content"]
            assert json.loads(listing) == {"files": ["setup.md"], "truncated": False}
            print(listing, flush=True)
            messages = model.calls[-1]["messages"]
            detail = messages[-1]["content"][0]["content"]
            assert "setup.md" in detail and '"line": 2' in detail
            print(detail, flush=True)
        assert not {tool, list_tool}.intersection(session.components.registry.names())


if __name__ == "__main__":
    main()
