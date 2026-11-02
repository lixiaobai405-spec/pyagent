import pytest

from python_agent.config import ConfigError, Settings

ALIASES = ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_AUTH_TOKEN", "ANTHROPIC_API_KEY",
           "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "OPENAI_BASE_URL",
           "MODEL_ID", "MODEL_PROTOCOL", "LLM_KEEP_REASONING"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ALIASES:
        monkeypatch.delenv(name, raising=False)


def load(tmp_path, body):
    env = tmp_path / ".env"
    env.write_text(body, encoding="utf-8")
    return Settings.load(tmp_path, env)


def test_protocol_defaults_to_anthropic(tmp_path):
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\n").protocol == "anthropic"


def test_invalid_protocol_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        load(tmp_path, "MODEL_PROTOCOL=gemini\nMODEL_ID=m\nANTHROPIC_API_KEY=k\n")


def test_neutral_variables_win_over_legacy(tmp_path):
    settings = load(tmp_path, "LLM_MODEL=neutral\nLLM_API_KEY=neutral-key\nLLM_BASE_URL=https://x/v1\n"
                              "MODEL_ID=legacy\nANTHROPIC_API_KEY=legacy-key\nANTHROPIC_BASE_URL=https://y\n")
    assert (settings.model, settings.api_key, settings.base_url) == ("neutral", "neutral-key", "https://x/v1")


def test_openai_protocol_prefers_openai_legacy_names(tmp_path):
    settings = load(tmp_path, "MODEL_PROTOCOL=openai\nANTHROPIC_API_KEY=a-key\nOPENAI_API_KEY=o-key\n"
                              "ANTHROPIC_BASE_URL=https://a\nOPENAI_BASE_URL=https://o\nMODEL_ID=m\n")
    assert (settings.api_key, settings.base_url) == ("o-key", "https://o")


def test_keep_reasoning_defaults_to_true_and_parses_false(tmp_path):
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\n").keep_reasoning is True
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\nLLM_KEEP_REASONING=false\n").keep_reasoning is False


def test_invalid_keep_reasoning_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\nLLM_KEEP_REASONING=maybe\n")


def test_missing_credentials_message_keeps_legacy_hint(tmp_path):
    with pytest.raises(ConfigError) as excinfo:
        Settings(workspace=tmp_path).validate()
    assert "MODEL_ID" in str(excinfo.value) and "LLM_MODEL" in str(excinfo.value)
