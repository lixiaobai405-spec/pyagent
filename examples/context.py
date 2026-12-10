"""离线演示轮次时间、完整工具正文和手动压缩。"""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.llm.translate import to_openai_messages
from python_agent.mechanisms.context import ContextManager
from python_agent.session import AgentSession


def main():
    with TemporaryDirectory(prefix="agent-context-") as directory:
        root = Path(directory)
        (root / "data.txt").write_text("verification passed", encoding="utf-8")
        tool_model = FakeModel([tool_response("read_file", {"path": "data.txt"}), "已核对"])
        with patch("python_agent.core.loop.datetime") as clock:
            clock.now.side_effect = [datetime(2026, 12, 8, 10, 0), datetime(2026, 12, 8, 10, 0, 1)]
            with AgentSession(Settings(root, model="fake", enable_memory=False), model=tool_model) as session:
                assert session.submit("读取 data.txt").status == "allow"
            assert clock.now.call_count == 1
        first, second = [to_openai_messages(call["messages"], system=call["system"]) for call in tool_model.calls]
        assert second[:len(first)] == first
        print("同一轮读取文件后，上一条请求仍是下一条请求的完整消息前缀。")

        model = FakeModel(["已读取证据；剩余任务是报告验证结果。"])
        manager = ContextManager(root, model)
        messages = [
            {"role": "user", "content": "读取证据并报告"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "read-1", "name": "read_file", "input": {"path": "data.txt"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "read-1", "content": "evidence " * 26000}]},
            {"role": "user", "content": "[Scheduled] 核对数据"},
        ]
        manager.prepare(messages, "读取证据并报告")
        assert messages[2]["content"][0]["content"] == "evidence " * 26000
        print("完整工具结果字符数", len(messages[2]["content"][0]["content"]))
        compacted = manager.compact(messages, "读取证据并报告")
        assert len(compacted) == 1 and "Authoritative request" in compacted[0]["content"]
        assert list((root / ".transcripts").glob("*.jsonl"))
        print(compacted[0]["content"])


if __name__ == "__main__":
    main()
