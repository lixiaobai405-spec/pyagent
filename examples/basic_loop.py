"""正式 AgentSession 的最小工具回合，不访问真实模型。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.session import AgentSession


def main():
    with TemporaryDirectory(prefix="agent-loop-") as directory:
        root = Path(directory)
        (root / "hello.txt").write_text("hello from temporary workspace", encoding="utf-8")
        model = FakeModel([
            tool_response("read_file", {"path": "hello.txt"}, "read-1"),
            "读取结果：hello from temporary workspace。",
        ])
        settings = Settings(workspace=root, model="demo", enable_memory=False)
        with AgentSession(settings, model=model) as session:
            result = session.submit("读取 hello.txt 并报告结果")
            assert result.status == "allow" and "hello from" in result.text
            tool_result = session.history[2]["content"][0]
            assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "read-1"
            print("Status:", result.status)
            print(result.text)
            print("History roles:", [message["role"] for message in session.history])
            print("Model calls:", len(model.calls))


if __name__ == "__main__":
    main()
