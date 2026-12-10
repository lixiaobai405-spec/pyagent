from types import SimpleNamespace as NS

from python_agent.config import Settings
from python_agent.session import AgentSession
from python_agent.core.models import ModelResponse


def test_refusal_reaches_session_output(tmp_path):
    response = NS(choices=[NS(finish_reason="stop", message=NS(content=None, refusal="Cannot assist."))], usage=None)
    client = NS(chat=NS(completions=NS(create=lambda **kwargs: response)))
    with AgentSession(Settings(tmp_path, protocol="openai", model="fake", enable_memory=False), client=client) as session:
        assert session.submit("offline request").text == "Cannot assist."


def test_full_context_error_with_numeric_counts_stops_without_summary_or_retry(tmp_path):
    class ContextError(Exception):
        status_code = 400
    class Model:
        def __init__(self):
            self.calls = []
        def complete(self, messages, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                raise ContextError("maximum context length exceeded: requested 5290 tokens (4290 in messages)")
            text = "summary" if len(self.calls) == 2 else "recovered"
            return ModelResponse([{"type": "text", "text": text}])
    model = Model()
    with AgentSession(Settings(tmp_path, model="fake", enable_memory=False), model=model) as session:
        session.components.loop.recovery.sleep = lambda _: None
        result = session.submit("offline request")
        assert result.status == "error" and "上下文窗口" in result.reason
        assert len(model.calls) == 1
        assert not list((tmp_path / ".transcripts").glob("*.jsonl"))
