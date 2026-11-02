"""Read one explicit dotenv file without changing the process environment."""

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import dotenv_values

PROTOCOLS = ("anthropic", "openai")
PLACEHOLDER_KEYS = {"your-api-key", "sk-ant-xxx", "<your-api-key>"}
BOOLEANS = {"true": True, "1": True, "false": False, "0": False}
PROTOCOL_ERROR = "MODEL_PROTOCOL 只能是 anthropic 或 openai"


class ConfigError(ValueError):
    pass


CREDENTIAL_NAMES = {
    "anthropic": ("LLM_API_KEY", "ANTHROPIC_API_KEY"),
    "openai": ("LLM_API_KEY", "OPENAI_API_KEY"),
}
BASE_URL_NAMES = {
    "anthropic": ("LLM_BASE_URL", "ANTHROPIC_BASE_URL"),
    "openai": ("LLM_BASE_URL", "OPENAI_BASE_URL"),
}
TOKEN_NAMES = {
    "anthropic": ("LLM_AUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN"),
    "openai": ("LLM_AUTH_TOKEN",),
}
MODEL_NAMES = ("LLM_MODEL", "MODEL_ID")


@dataclass(frozen=True)
class Settings:
    workspace: Path
    protocol: str = "anthropic"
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
    keep_reasoning: bool = True

    def validate(self, *, require_credentials: bool = True) -> None:
        if not self.workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{self.workspace}")
        if self.protocol not in PROTOCOLS:
            raise ConfigError(PROTOCOL_ERROR)
        if self.max_turns < 1 or self.goal_block_cap < 1 or self.api_timeout <= 0:
            raise ConfigError("MAX_TURNS、GOAL_STOP_BLOCK_CAP 和 API_TIMEOUT 必须大于 0")
        if require_credentials and (not self.model or not (self.api_key or self.auth_token)):
            raise ConfigError("请在 .env 或环境变量中设置 LLM_MODEL（兼容 MODEL_ID）"
                              "和 LLM_API_KEY（兼容 ANTHROPIC_API_KEY / OPENAI_API_KEY）"
                              "或 LLM_AUTH_TOKEN（兼容 ANTHROPIC_AUTH_TOKEN）")
        if require_credentials and (self.api_key in PLACEHOLDER_KEYS or self.auth_token in PLACEHOLDER_KEYS
                                    or self.model == "your-model-id"):
            raise ConfigError("请将 .env 中的示例 API key 和模型名替换为你自己的配置")

    @classmethod
    def load(cls, workspace: Path, env_file: Path | None = None) -> "Settings":
        # Never search parents or expand ${...} using unrelated process secrets.
        values = dict(dotenv_values(env_file, interpolate=False)) if env_file and env_file.is_file() else {}
        values.update(os.environ)

        # 优先级按变量名而不是来源：先中立 LLM_*，再当前协议自己的旧名；
        # 属于另一套协议的旧名永不参与解析，避免把凭据和端点交叉使用。
        # 进程环境只对同名变量覆盖 .env 中的值。
        def pick(names):
            for name in names:
                found = values.get(name)
                if found:
                    return found
            return None

        def boolean(name, default: bool) -> bool:
            raw = values.get(name)
            if raw is None or not str(raw).strip():
                return default
            token = str(raw).strip().lower()
            if token not in BOOLEANS:
                raise ConfigError(f"{name} 只能是 true/false/1/0")
            return BOOLEANS[token]

        raw_protocol = values.get("MODEL_PROTOCOL")
        protocol = (str(raw_protocol).strip().lower()
                    if raw_protocol and str(raw_protocol).strip() else "anthropic")
        if protocol not in PROTOCOLS:
            raise ConfigError(PROTOCOL_ERROR)
        try:
            return cls(
                workspace=workspace.resolve(), protocol=protocol,
                model=pick(MODEL_NAMES) or "",
                api_key=pick(CREDENTIAL_NAMES[protocol]) or "",
                auth_token=pick(TOKEN_NAMES[protocol]) or "",
                base_url=pick(BASE_URL_NAMES[protocol]),
                fallback_model=pick(("FALLBACK_MODEL_ID",)),
                evaluator_model=pick(("GOAL_EVALUATOR_MODEL_ID",)),
                max_turns=int(pick(("MAX_TURNS",)) or 40),
                goal_block_cap=int(pick(("GOAL_STOP_BLOCK_CAP",)) or 8),
                api_timeout=float(pick(("API_TIMEOUT",)) or 120),
                enable_memory=boolean("ENABLE_MEMORY", True),
                keep_reasoning=boolean("LLM_KEEP_REASONING", True),
            )
        except ConfigError:
            raise
        except (ValueError, TypeError) as exc:
            raise ConfigError("配置格式错误，请检查轮数、超时和 ENABLE_MEMORY / LLM_KEEP_REASONING") from exc
