"""OpenAI Chat Completions 协议适配：认证与线上格式只在此处处理。"""

from .translate import from_openai_response, to_openai_messages, to_openai_tools


def create_client(settings):
    from openai import OpenAI
    credential = settings.api_key or settings.auth_token
    return OpenAI(api_key=credential, base_url=settings.base_url,
                  timeout=settings.api_timeout, max_retries=0)


class OpenAIModel:
    def __init__(self, client, model_name, keep_reasoning=True):
        self.client = client
        self.model_name = model_name
        self.keep_reasoning = keep_reasoning

    def _create(self, params):
        try:
            return self.client.chat.completions.create(**params)
        except Exception as exc:
            if "max_completion_tokens" not in str(exc):
                raise
            retry = {key: value for key, value in params.items() if key != "max_tokens"}
            retry["max_completion_tokens"] = params["max_tokens"]
            return self.client.chat.completions.create(**retry)

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        params = {"model": model or self.model_name,
                  "messages": to_openai_messages(messages, system=system, keep_reasoning=self.keep_reasoning),
                  "max_tokens": max_tokens}
        if tools:
            params["tools"] = to_openai_tools(tools)
        return from_openai_response(self._create(params), keep_reasoning=self.keep_reasoning)
