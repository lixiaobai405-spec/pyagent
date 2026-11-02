"""离线演示 OpenAI 协议的消息翻译：不联网、不需要凭据。"""

from types import SimpleNamespace as NS

from python_agent.llm.openai import OpenAIModel


class FakeCompletions:
    def __init__(self):
        self.captured = None

    def create(self, **kwargs):
        self.captured = kwargs
        return NS(choices=[NS(finish_reason="tool_calls", message=NS(
                    content=None, reasoning_content="需要先读取文件",
                    tool_calls=[NS(id="call_1", function=NS(name="read_file",
                                                            arguments='{"path": "README.md"}'))]))],
                  usage=NS(prompt_tokens=12, completion_tokens=8))


class FakeClient:
    def __init__(self):
        self.chat = NS(completions=FakeCompletions())


def main():
    client = FakeClient()
    model = OpenAIModel(client, "demo-model")
    history = [
        {"role": "user", "content": "读一下 README"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1",
                                           "name": "read_file", "input": {"path": "README.md"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1",
                                      "content": "# Python Agent"}]},
    ]
    tools = [{"name": "read_file", "description": "读文件",
              "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                               "required": ["path"]}}]
    response = model.complete(history, system="demo", tools=tools)
    for message in client.chat.completions.captured["messages"]:
        print(message)
    print("stop_reason:", response.stop_reason)
    print("tool_calls:", [(call.name, call.input) for call in response.tool_calls])


if __name__ == "__main__":
    main()
