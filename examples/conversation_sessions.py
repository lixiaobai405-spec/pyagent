"""离线演示会话续接、编号回查和项目移走后的追踪查询。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.cli import main as cli_main
from python_agent.config import Settings
from python_agent.core.models import ModelResponse
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.session import AgentSession


class DemoModel:
    def complete(self, messages, **kwargs):
        if len(messages) == 1:
            text = "记好了，实验使用蓝色。"
        elif isinstance(messages[-1]["content"], str):
            return ModelResponse([{"type": "tool_use", "id": "notes", "name": "read_file",
                                  "input": {"path": "notes.txt"}}], "tool_use")
        else:
            text = "你之前选了蓝色。"
        return ModelResponse([{"type": "text", "text": text}])


def main():
    with TemporaryDirectory(prefix="python-agent-sessions-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("实验颜色：蓝色\n", encoding="utf-8")
        agent_home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(agent_home, workspace)
        working_entry = agent_home.register(workspace)
        conversations = ConversationStore(agent_home)
        identity = ModelIdentity("anthropic", "offline-demo", "demo-model")
        saved = conversations.create(working_entry.id, "实验笔记", identity)
        settings = Settings(workspace, model="demo-model", enable_memory=False)

        with conversations.writer(working_entry.id, saved.id) as writer:
            with AgentSession(settings, model=DemoModel(), storage=storage,
                              managed_writer=writer, trace_enabled=True) as session:
                assert session.submit("这次实验使用蓝色。").status == "allow"

        with conversations.writer(working_entry.id, saved.id) as writer:
            with AgentSession(settings, model=DemoModel(), storage=storage,
                              managed_writer=writer, trace_enabled=True) as session:
                assert session.submit("我们此前选了什么颜色？").final_text == "你之前选了蓝色。"
                listing = session.submit("/trace session").text
                assert "第 2 轮" in listing
                print(listing)

        workspace.rename(root / "moved-workspace")
        offline = ["--agent-home", str(agent_home.root), "--env-file", str(root / "absent.env"), "--sessions"]
        assert cli_main([*offline, "history", saved.id]) == 0
        assert cli_main([*offline, "trace", saved.id, "2", "01"]) == 0


if __name__ == "__main__":
    main()
