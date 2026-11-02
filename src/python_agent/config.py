"""Read one explicit dotenv file without changing the process environment."""

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import dotenv_values


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    workspace: Path
    model: str = ""
    api_key: str = field(default="", repr=False)
    auth_token: str = field(default="", repr=False)
    base_url: str | None = None
    fallback_model: str | None = None
    evaluator_model: str | None = None
    max_turns: int = 40
    goal_block_cap: int = 8
    api_timeout: float = 120
    enable_memory: bool = True

    def validate(self, *, require_credentials: bool = True) -> None:
        if not self.workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{self.workspace}")
        if self.max_turns < 1 or self.goal_block_cap < 1 or self.api_timeout <= 0:
            raise ConfigError("MAX_TURNS、GOAL_STOP_BLOCK_CAP 和 API_TIMEOUT 必须大于 0")
        if require_credentials and (not self.model or not (self.api_key or self.auth_token)):
            raise ConfigError("请在 .env 或环境变量中设置 MODEL_ID 和 ANTHROPIC_API_KEY（或 ANTHROPIC_AUTH_TOKEN）")
        if require_credentials and (self.api_key in {"your-api-key", "sk-ant-xxx"} or self.model == "your-model-id"):
            raise ConfigError("请将 .env 中的示例 API key 和模型名替换为你自己的配置")

    @classmethod
    def load(cls, workspace: Path, env_file: Path | None = None) -> "Settings":
        # Never search parents or expand ${...} using unrelated process secrets.
        values = dict(dotenv_values(env_file, interpolate=False)) if env_file and env_file.is_file() else {}
        values.update(os.environ)
        def value(name, default=None):
            return values.get(name) or default
        try:
            memory = str(value("ENABLE_MEMORY", "true")).lower()
            if memory not in {"true", "false", "1", "0"}:
                raise ValueError("ENABLE_MEMORY must be true/false")
            return cls(
                workspace=workspace.resolve(), model=value("MODEL_ID", ""),
                api_key=value("ANTHROPIC_API_KEY", ""), auth_token=value("ANTHROPIC_AUTH_TOKEN", ""),
                base_url=value("ANTHROPIC_BASE_URL"), fallback_model=value("FALLBACK_MODEL_ID"),
                evaluator_model=value("GOAL_EVALUATOR_MODEL_ID"),
                max_turns=int(value("MAX_TURNS", "40")),
                goal_block_cap=int(value("GOAL_STOP_BLOCK_CAP", "8")),
                api_timeout=float(value("API_TIMEOUT", "120")), enable_memory=memory in {"true", "1"},
            )
        except (ValueError, TypeError) as exc:
            raise ConfigError("配置格式错误，请检查轮数、超时和 ENABLE_MEMORY") from exc

