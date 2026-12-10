from dataclasses import replace
from types import SimpleNamespace

from python_agent.cli import main
from python_agent.llm.providers import PROVIDERS


CATALOG = '''
[models.openai-luna]
provider = "openai"
protocol = "openai_responses"
model = "gpt-6-luna"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }
'''


def configure_named_model(tmp_path, monkeypatch):
    home = tmp_path / "data"
    home.mkdir()
    (home / "models.toml").write_text(CATALOG, encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai-key")
    return home


def test_named_start_uses_responses_and_last_env_file(tmp_path, monkeypatch, capsys):
    home = configure_named_model(tmp_path, monkeypatch)
    initial = tmp_path / "default.env"
    initial.write_text("API_TIMEOUT=41\n", encoding="utf-8")
    alternate = tmp_path / "another.env"
    alternate.write_text("API_TIMEOUT=17\nLLM_API_KEY=offline-mimo-key\n", encoding="utf-8")
    observed = []

    def fake_create(**request):
        assert request["model"] == "gpt-6-luna"
        return {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "offline success"},
        ]}]}

    def create_client(settings):
        observed.append(settings)
        return SimpleNamespace(responses=SimpleNamespace(create=fake_create), close=lambda: None)

    monkeypatch.setitem(PROVIDERS, "openai_responses",
                        replace(PROVIDERS["openai_responses"], create_client=create_client))
    assert main(["--workspace", str(tmp_path), "--agent-home", str(home),
                 "--env-file", str(initial), "--env-file", str(alternate),
                 "--model", "openai-luna", "--no-memory", "--trace", "off", "offline prompt"]) == 0
    settings, = observed
    assert settings.api_timeout == 17
    assert settings.api_key == "offline-openai-key"
    assert settings.proxy_url == "http://127.0.0.1:7890"
    assert "offline success" in capsys.readouterr().out


def test_named_start_validates_independent_search_before_client(tmp_path, monkeypatch, capsys):
    home = configure_named_model(tmp_path, monkeypatch)

    def unexpected_client(_settings):
        raise AssertionError("model client created before validating search settings")

    monkeypatch.setitem(PROVIDERS, "openai_responses",
                        replace(PROVIDERS["openai_responses"], create_client=unexpected_client))
    assert main(["--workspace", str(tmp_path), "--agent-home", str(home),
                 "--env-file", str(tmp_path / "empty.env"), "--model", "openai-luna", "--web"]) == 2
    assert "MIMO_SEARCH_API_KEY" in capsys.readouterr().err


def test_offline_history_skips_invalid_model_catalog(tmp_path, capsys):
    (tmp_path / "models.toml").write_text("[not valid TOML", encoding="utf-8")
    assert main(["--agent-home", str(tmp_path), "--model", "missing", "--sessions", "list"]) == 0
    assert "没有已登记的工作区" in capsys.readouterr().out


def test_model_command_as_single_prompt_is_rejected_locally(tmp_path, capsys):
    assert main(["--workspace", str(tmp_path), "--agent-home", str(tmp_path / "data"),
                 "--env-file", str(tmp_path / "empty.env"), "/model use openai-luna"]) == 2
    assert "/model 是交互命令" in capsys.readouterr().err
