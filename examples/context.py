"""保存旧工具输出，再使用固定摘要压缩对话。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel
from python_agent.mechanisms.context import ContextManager


def main():
    with TemporaryDirectory(prefix="agent-context-") as directory:
        root = Path(directory)
        model = FakeModel(["已读取证据；剩余任务是报告验证结果。"])
        manager = ContextManager(root, model)
        messages = [
            {"role": "user", "content": "读取证据并报告"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "read-1", "name": "read_file", "input": {"path": "data.txt"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "read-1", "content": "evidence " * 1000}]},
            {"role": "assistant", "content": [{"type": "text", "text": "已读取"}]},
        ]
        manager.budget.micro_compact(messages, target_chars=1000, keep_recent=0)
        assert (root / ".task_outputs/tool-results/read-1.txt").is_file()
        print(messages[2]["content"][0]["content"])
        compacted = manager.compact(messages, "读取证据并报告")
        assert len(compacted) == 1 and "Authoritative request" in compacted[0]["content"]
        assert list((root / ".transcripts").glob("*.jsonl"))
        print(compacted[0]["content"])


if __name__ == "__main__":
    main()
