# One tool call in Python

Run the following as a Python script in the environment where `python_agent` is installed. The simulated model requests `read_file` once and uses the tool result in its answer. The workspace and sample file are temporary.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.config import Settings
from python_agent.core.models import ModelResponse
from python_agent.session import AgentSession


class DemoModel:
    def complete(self, messages, **_):
        tool_id = "read-status"
        blocks = messages[-1]["content"]
        if isinstance(blocks, list):
            result = next(
                block for block in blocks
                if block.get("type") == "tool_result"
                and block.get("tool_use_id") == tool_id
            )
            return ModelResponse([{"type": "text", "text": result["content"].strip()}])
        return ModelResponse([{
            "type": "tool_use",
            "id": tool_id,
            "name": "read_file",
            "input": {"path": "status.txt"},
        }], stop_reason="tool_use")


with TemporaryDirectory(prefix="pyagent-one-tool-") as directory:
    workspace = Path(directory)
    (workspace / "status.txt").write_text("Build ready\n", encoding="utf-8")
    settings = Settings(workspace=workspace, model="offline-demo", enable_memory=False)
    with AgentSession(settings, model=DemoModel(), trace_enabled=False) as session:
        result = session.submit("Read status.txt and tell me the result.")
    assert result.text == "Build ready", result
    print(result.text)
```

Expected output is `Build ready`. The call ID links the result to the model's request. One way to confirm the answer comes from the tool is to change the file content and the expected output, then rerun the example.
