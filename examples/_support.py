"""示例与机制测试可使用的确定性模型，不读取配置或访问网络。"""

from copy import deepcopy
from python_agent.core.models import ModelResponse


def text_response(text):
    return ModelResponse([{"type": "text", "text": text}], input_tokens=10, output_tokens=5)


def tool_response(name, arguments, ident="call-1"):
    return ModelResponse([{"type": "tool_use", "id": ident, "name": name, "input": arguments}], stop_reason="tool_use", input_tokens=10, output_tokens=5)


class FakeModel:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append({"messages": deepcopy(messages), **kwargs})
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return text_response(value) if isinstance(value, str) else value
