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


def test_openai_without_reasoning_prints_notice(tmp_path, capsys):
    from python_agent.cli import warn_keep_reasoning
    from python_agent.config import Settings
    warn_keep_reasoning(Settings(workspace=tmp_path, protocol="openai", keep_reasoning=False))
    assert "LLM_KEEP_REASONING" in capsys.readouterr().err
    warn_keep_reasoning(Settings(workspace=tmp_path, protocol="openai", keep_reasoning=True))
    assert capsys.readouterr().err == ""
