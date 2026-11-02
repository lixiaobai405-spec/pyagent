# tests/llm/test_providers.py
import pytest

from python_agent.config import ConfigError, Settings
from python_agent.llm.anthropic import AnthropicModel
from python_agent.llm.openai import OpenAIModel
from python_agent.llm.providers import provider_for


class StubClient:
    def close(self):
        pass


def settings(tmp_path, **overrides):
    values = {"workspace": tmp_path, "model": "m", "api_key": "k"}
    values.update(overrides)
    return Settings(**values)


def test_anthropic_is_the_default_provider(tmp_path):
    provider = provider_for(settings(tmp_path))
    assert isinstance(provider.create_model(StubClient(), settings(tmp_path)), AnthropicModel)


def test_openai_provider_builds_openai_model(tmp_path):
    current = settings(tmp_path, protocol="openai", keep_reasoning=False)
    model = provider_for(current).create_model(StubClient(), current)
    assert isinstance(model, OpenAIModel) and model.keep_reasoning is False


def test_unknown_protocol_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        provider_for(settings(tmp_path, protocol="gemini"))
