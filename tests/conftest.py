from types import SimpleNamespace as NS

import pytest

from python_agent.config import Settings
from python_agent.session import AgentSession


def response(text="done", *, tools=()):
    return NS(content=[NS(type="tool_use", id=ident, name=name, input=args) for ident, name, args in tools]
              if tools else [NS(type="text", text=text)],
              stop_reason="tool_use" if tools else "end_turn", usage=NS(input_tokens=10, output_tokens=5))


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = next(self.responses)
        if isinstance(item, Exception):
            raise item
        return item


class Evaluator:
    def __init__(self, evaluations):
        self.evaluations = iter(evaluations)
        self.calls = []

    async def evaluate(self, condition, messages):
        self.calls.append((condition, list(messages)))
        item = next(self.evaluations)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def make_session(tmp_path):
    sessions = []
    def make(responses, evaluations=(), **overrides):
        defaults = {"model": "fake-model", "enable_memory": False}
        defaults.update(overrides)
        settings = Settings(workspace=tmp_path, **defaults)
        client = FakeClient(responses)
        evaluator = Evaluator(evaluations)
        session = AgentSession(settings, client=client, evaluator=evaluator)
        sessions.append(session)
        return session
    yield make
    for session in sessions:
        session.close()

