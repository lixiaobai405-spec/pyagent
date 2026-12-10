import os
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


@pytest.fixture(autouse=True)
def clean_proxy_env(monkeypatch):
    """隔离宿主环境里的畸形代理配置，避免无关测试因 httpx 解析失败。"""
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if raw:
            monkeypatch.setenv(name, ",".join(part for part in raw.split(",") if part and "[" not in part))


CONFIG_ENV_NAMES = (
    "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_AUTH_TOKEN", "LLM_KEEP_REASONING",
    "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "MODEL_ID", "MODEL_PROTOCOL",
    "ENABLE_MEMORY", "MAX_TURNS", "GOAL_STOP_BLOCK_CAP", "API_TIMEOUT",
    "FALLBACK_MODEL_ID", "GOAL_EVALUATOR_MODEL_ID",
    "ENABLE_WEB", "MIMO_SEARCH_API_KEY", "WEB_SEARCH_MODEL", "WEB_SEARCH_MAX_KEYWORDS", "WEB_TIMEOUT",
    "WEB_SEARCH_PROVIDER", "TAVILY_API_KEY", "TAVILY_SEARCH_DEPTH", "TAVILY_USD_PER_CREDIT",
    "AMAP_MAPS_API_KEY", "CONTEXT7_API_KEY",
)


@pytest.fixture(autouse=True)
def clean_config_env(monkeypatch):
    """测试不依赖开发者 shell 中导出的模型配置。"""
    for name in CONFIG_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def isolate_agent_home(tmp_path, monkeypatch):
    """真实 CLI 和子进程测试与本机用户数据隔离。"""
    monkeypatch.setenv("PYAGENT_HOME", str(tmp_path / "agent-home"))


@pytest.fixture(autouse=True)
def model_directory(tmp_path, monkeypatch):
    """Keep installed model defaults and local credential files out of tests."""
    root = tmp_path / "model"
    monkeypatch.setattr("python_agent.model_profiles.MODEL_ROOT", root)
    return root
