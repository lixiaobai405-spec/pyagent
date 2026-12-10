"""离线演示首次采集、刷新及普通请求使用最新项目概览。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.session import AgentSession


def main():
    with TemporaryDirectory(prefix="python-agent-overview-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        source = workspace / "src"
        source.mkdir(parents=True)
        (source / "demo.py").write_text('print("实验日志")\n', encoding="utf-8")
        agent_home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(agent_home, workspace)
        settings = Settings(workspace, model="demo", enable_memory=False)
        model = FakeModel(["已收到最新项目概览。"])

        readme = workspace / "README.md"
        instructions = "\n\n入口见 `src/demo.py`。\n\n```powershell\npython src/demo.py\n```\n"
        initial_title = "实验日志工具"
        current_title = "实验日志与导出工具"
        readme.write_text(f"# {initial_title}{instructions}", encoding="utf-8")

        with AgentSession(settings, model=model, storage=storage) as session:
            first = session.submit("/project")
            assert first.status == "status" and initial_title in first.text
            assert "自上次概览观察到的变化" not in first.text
            print(f"首次采集\n{first.text}\n")

            readme.write_text(f"# {current_title}{instructions}", encoding="utf-8")
            refreshed = session.submit("/project")
            assert refreshed.status == "status" and current_title in refreshed.text
            assert "资料内容变化 · `README.md`" in refreshed.text
            assert not model.calls and not session.history
            print(f"刷新\n{refreshed.text}\n")
            print(f"两次采集的模型调用次数 {len(model.calls)}")

            chat = session.submit("请根据当前项目概览说明启动入口。")
            assert chat.status == "allow" and len(model.calls) == 1
            call = model.calls[0]
            assert current_title in call["system"] and initial_title not in call["system"]
            assert "自上次概览观察到的变化" not in call["system"]
            assert current_title not in str(call["messages"])
            print(f"模拟模型回复  {chat.text}")


if __name__ == "__main__":
    main()
