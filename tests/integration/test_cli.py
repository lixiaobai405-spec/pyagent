import os
from pathlib import Path
import subprocess
import sys


ENV_PREFIXES = ("ANTHROPIC_", "OPENAI_", "LLM_", "MODEL_")


def run(*args, cwd):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(ENV_PREFIXES) and key != "MODEL_ID"}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, "-m", "python_agent", *args], cwd=cwd,
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)


def test_help_does_not_need_credentials(tmp_path):
    result = run("--help", cwd=tmp_path)
    assert result.returncode == 0 and "--workspace" in result.stdout
    assert not list(tmp_path.iterdir())


def test_missing_credentials_does_not_make_request(tmp_path):
    result = run("hello", cwd=tmp_path)
    assert result.returncode == 2
    assert "MODEL_ID" in result.stderr
    assert not list(tmp_path.iterdir())


def test_offline_demo_and_resume_without_credentials(tmp_path):
    first = run("--demo", cwd=tmp_path)
    assert first.returncode == 0, first.stderr
    assert "OFFLINE DEMO: status=completed" in first.stdout
    second = run("--resume", cwd=tmp_path)
    assert second.returncode == 0, second.stderr
    assert "agents=0 tokens=0" in second.stdout


def test_resume_without_history_has_actionable_error(tmp_path):
    result = run("--resume", cwd=tmp_path)
    assert result.returncode == 2 and "--demo" in result.stderr


def test_offline_demo_and_resume_ignore_unavailable_agent_home(tmp_path, monkeypatch, capsys):
    from python_agent import cli
    from python_agent.infrastructure.agent_home import StorageError

    def inaccessible(*args):
        raise StorageError("unavailable agent home")

    monkeypatch.setattr(cli, "resolve_agent_home", inaccessible)
    base = ["--workspace", str(tmp_path)]
    assert cli.main([*base, "--demo"]) == 0
    assert cli.main([*base, "--resume"]) == 0
    assert "OFFLINE DEMO" in capsys.readouterr().out
    assert cli.main([*base, "--demo", "--trace-failed"]) == 2
    assert "--trace-history" in capsys.readouterr().err
    assert cli.main([*base, "--demo", "prompt"]) == 2
    assert "prompt" in capsys.readouterr().err
    assert cli.main([*base, "--usage", "all"]) == 2
    assert "unavailable agent home" in capsys.readouterr().err


def test_openai_without_reasoning_prints_notice(tmp_path, capsys):
    from python_agent.cli import warn_keep_reasoning
    from python_agent.config import Settings
    warn_keep_reasoning(Settings(workspace=tmp_path, protocol="openai", keep_reasoning=False))
    assert "LLM_KEEP_REASONING" in capsys.readouterr().err
    warn_keep_reasoning(Settings(workspace=tmp_path, protocol="openai", keep_reasoning=True))
    assert capsys.readouterr().err == ""


def test_cli_displays_actionable_openai_proxy_failure(tmp_path, monkeypatch, capsys):
    import httpx2
    import openai

    from python_agent import cli
    from python_agent.config import Settings

    def load_proxy_settings(cls, workspace, env_file):
        return cls(workspace=workspace, protocol="openai_responses", model="test-model",
                   api_key="synthetic-api-key", base_url="https://api.openai.com/v1",
                   proxy_url="http://user:synthetic-proxy-password@127.0.0.1:7890")

    attempts = []

    def fail(request):
        attempts.append(request.url.path)
        raise httpx2.ProxyError("407 synthetic-proxy-password")

    transport = httpx2.Client(transport=httpx2.MockTransport(fail))
    monkeypatch.setattr(Settings, "load", classmethod(load_proxy_settings))
    monkeypatch.setattr(openai, "DefaultHttpx2Client", lambda **kwargs: transport)
    assert cli.main(["--workspace", str(tmp_path), "--no-memory", "--trace", "off", "hello"]) == 1
    output = capsys.readouterr()
    assert "OpenAI 代理" in output.out
    assert "proxy_url" in output.out
    assert "synthetic-proxy-password" not in output.out + output.err
    assert "synthetic-api-key" not in output.out + output.err
    assert attempts == ["/v1/responses"]
    assert transport.is_closed
