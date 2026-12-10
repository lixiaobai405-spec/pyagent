import pytest

from python_agent.config import ConfigError, Settings

ENV_NAMES = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_AUTH_TOKEN", "ANTHROPIC_API_KEY",
             "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "OPENAI_BASE_URL",
             "MODEL_ID", "MODEL_PROTOCOL", "LLM_KEEP_REASONING", "ENABLE_MEMORY", "MAX_TURNS",
             "GOAL_STOP_BLOCK_CAP", "API_TIMEOUT", "FALLBACK_MODEL_ID", "GOAL_EVALUATOR_MODEL_ID")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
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


def test_blank_values_mean_unset(tmp_path):
    settings = load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\n"
                              "MODEL_PROTOCOL=\nENABLE_MEMORY=\nLLM_KEEP_REASONING=\n")
    assert settings.protocol == "anthropic"
    assert settings.enable_memory is True
    assert settings.keep_reasoning is True


def test_auth_token_neutral_wins_over_legacy(tmp_path):
    settings = load(tmp_path, "MODEL_ID=m\nLLM_AUTH_TOKEN=neutral-token\nANTHROPIC_AUTH_TOKEN=legacy-token\n")
    assert settings.auth_token == "neutral-token"


def test_process_env_wins_over_file_for_neutral_names(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "from-env")
    monkeypatch.setenv("LLM_API_KEY", "key-from-env")
    settings = load(tmp_path, "LLM_MODEL=from-file\nLLM_API_KEY=key-from-file\n")
    assert (settings.model, settings.api_key) == ("from-env", "key-from-env")


def test_validate_rejects_unknown_protocol_on_direct_construction(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        Settings(workspace=tmp_path, protocol="gemini").validate(require_credentials=False)


def test_placeholder_auth_token_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        Settings(workspace=tmp_path, model="m", auth_token="sk-ant-xxx").validate()


def test_no_cross_protocol_credential_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openai.example/v1")
    settings = load(tmp_path, "MODEL_ID=m\nANTHROPIC_AUTH_TOKEN=anthropic-token\n")
    assert settings.protocol == "anthropic"
    assert settings.api_key == ""
    assert settings.base_url is None
    assert settings.auth_token == "anthropic-token"


def test_openai_protocol_ignores_anthropic_credentials(tmp_path):
    settings = load(tmp_path, "MODEL_PROTOCOL=openai\nMODEL_ID=m\n"
                              "ANTHROPIC_API_KEY=anthropic-key\nANTHROPIC_BASE_URL=https://anthropic.example\n")
    assert settings.api_key == "" and settings.base_url is None and settings.auth_token == ""


def test_mcp_keys_use_own_settings_and_stay_out_of_repr(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTEXT7_API_KEY", "context7-from-env")
    settings = load(tmp_path, "LLM_API_KEY=model-only\nAMAP_MAPS_API_KEY=amap-from-file\n"
                              "CONTEXT7_API_KEY=context7-from-file\n")
    assert settings.amap_maps_api_key == "amap-from-file"
    assert settings.context7_api_key == "context7-from-env"
    assert "amap-from-file" not in repr(settings) and "context7-from-env" not in repr(settings)
