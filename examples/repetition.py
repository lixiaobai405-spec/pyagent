"""离线观察重复失败、提示和主动重跑的执行次数。"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from python_agent.config import Settings
from python_agent.session import AgentSession

from ._support import FakeModel, tool_response


def main():
    args = {"command": sys.executable, "arguments": ["-c", "raise SystemExit(16)"]}
    model = FakeModel([
        tool_response("bash", args, "check-1"),
        tool_response("bash", args, "check-2"),
        tool_response("bash", args, "check-3"),
        tool_response("bash", args | {"retry_failed": True}, "forced"),
        "收到两次失败、一条跳过回执和一次显式重跑的结果。",
    ])
    with TemporaryDirectory(prefix="agent-repetition-") as directory:
        settings = Settings(Path(directory), model="offline", enable_memory=False)
        with AgentSession(settings, model=model) as session:
            session.components.permissions.set_mode("no-prompt")
            assert session.submit("观察重复工具行为").status == "allow"
            assert "Repeated command returned" in model.calls[2]["system"]
            results = [block["content"] for message in session.history if isinstance(message["content"], list)
                       for block in message["content"] if block["type"] == "tool_result"]
            assert results[2].startswith("Repeated command skipped")
            print(results[2])
            print(results[3])


if __name__ == "__main__":
    main()
