"""无服务端会话状态的 Responses 适配；历史由本地 AgentSession 持有。"""

from .openai import request_openai
from .responses_translate import from_responses, to_responses_input, to_responses_tools


MIMO_CONTINUATION = (
    "Use the most recent successful tool result before making more calls. "
    "If it already answers the user's request, return the answer now. "
    "Repeat a tool call with identical arguments only when you need to refresh the result."
)


class ResponsesModel:
    def __init__(self, client, model_name, recorder=None, *, mimo_continuation=False, proxy_configured=False):
        self.client, self.model_name, self.recorder = client, model_name, recorder
        self.mimo_continuation = mimo_continuation
        self.proxy_configured = proxy_configured

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        items = to_responses_input(messages)
        params = {"model": model or self.model_name, "input": items,
                  "max_output_tokens": max_tokens, "store": False,
                  "include": ["reasoning.encrypted_content"]}
        if self.mimo_continuation and items and items[-1].get("type") == "function_call_output":
            system = f"{system}\n{MIMO_CONTINUATION}" if system else MIMO_CONTINUATION
        if system:
            params["instructions"] = system
        if tools:
            params["tools"] = to_responses_tools(tools)
        call = lambda: self.client.responses.create(**params)
        response = request_openai(call, self.recorder, "openai_responses", params["model"],
                                  proxy_configured=self.proxy_configured, payload=params)
        return from_responses(response)
