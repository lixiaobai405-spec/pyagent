"""Offline model switching and automatic resume with two simulated clients."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from python_agent.cli import main as run_cli
from python_agent.llm.providers import PROVIDERS


def main():
    with TemporaryDirectory(prefix="python-agent-model-switch-") as directory:
        workspace = Path(directory)
        home = workspace / "agent-home"
        home.mkdir()
        env_file = workspace / "demo.env"
        env_file.write_text("LLM_MODEL=mimo-v2.6-flash\nLLM_API_KEY=offline-mimo\n", encoding="utf-8")
        (home / "models.toml").write_text('''
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }

[providers.mimo]
protocol = "anthropic"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { env = "MIMO_API_KEY" }

[models.openai-sol-62]
provider = "openai"
model = "gpt-6.2-sol"

[models.openai-astra-62]
provider = "openai"
model = "gpt-6.2-astra"

[models.openai-terra-61]
provider = "openai"
model = "gpt-6.1-terra"

[models.openai-sol-61]
provider = "openai"
model = "gpt-6.1-sol"

[models.mimo-flash]
provider = "mimo"
model = "mimo-v2.6-flash"
''', encoding="utf-8")
        args = ["--workspace", str(workspace), "--agent-home", str(home), "--env-file", str(env_file),
                "--no-memory", "--trace", "off"]

        def mimo(_settings):
            return SimpleNamespace(messages=SimpleNamespace(create=lambda **_: SimpleNamespace(
                content=[SimpleNamespace(type="text", text="记下了，实验颜色是蓝色。")], stop_reason="end_turn",
            )), close=lambda: None)

        def openai(settings):
            assert settings.proxy_url == "http://127.0.0.1:7890"

            def answer(**request):
                assert any("蓝色" in item.get("content", "") for item in request["input"])
                return {"status": "completed", "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": "之前选了蓝色。"},
                ]}]}

            return SimpleNamespace(responses=SimpleNamespace(create=answer), close=lambda: None)

        providers = {"anthropic": replace(PROVIDERS["anthropic"], create_client=mimo),
                     "openai_responses": replace(PROVIDERS["openai_responses"], create_client=openai)}
        credentials = {"OPENAI_API_KEY": "offline-openai", "MIMO_API_KEY": "offline-mimo"}
        with patch.dict("os.environ", credentials, clear=True), patch.dict(PROVIDERS, providers):
            with patch("builtins.input", side_effect=["实验颜色是蓝色。", "/model", "1", "1", "y", "/quit"]):
                assert run_cli(args) == 0
            with patch("builtins.input", side_effect=["之前选了什么颜色？", "/quit"]):
                assert run_cli([*args, "--sessions", "continue"]) == 0


if __name__ == "__main__":
    main()
