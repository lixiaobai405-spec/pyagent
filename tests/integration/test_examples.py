"""逐个运行学习示例，确保文档中的入口可执行且默认离线。"""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted(path.stem for path in (ROOT / "examples").glob("*.py") if not path.name.startswith("_"))

ENV_PREFIXES = ("ANTHROPIC_", "OPENAI_", "LLM_", "MODEL_")


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(ENV_PREFIXES) and k != "MODEL_ID"}


@pytest.mark.parametrize("name", EXAMPLES)
def test_learning_example_runs_without_credentials(name):
    env = clean_env()
    env["PYTHONIOENCODING"] = "utf-8"
    # Windows asyncio 用 socketpair 创建内部唤醒管道，允许该标准库调用；
    # 示例自身及模型客户端的任何 socket.connect 仍被拒绝。
    script = f'''import runpy, socket, sys
original_connect = socket.socket.connect
def guarded_connect(sock, address):
    caller = sys._getframe(1)
    if (caller.f_code.co_filename == socket.__file__
            and caller.f_code.co_name == '_fallback_socketpair'):
        return original_connect(sock, address)
    raise RuntimeError('network disabled in examples')
socket.socket.connect = guarded_connect
runpy.run_module('examples.{name}', run_name='__main__')
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (ROOT / "docs" / "mechanisms").is_dir()
