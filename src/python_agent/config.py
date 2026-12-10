"""Read one explicit dotenv file without changing the process environment."""

from dataclasses import dataclass, field
import os
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import dotenv_values

PROTOCOLS = ("anthropic", "openai", "openai_responses")
PLACEHOLDER_KEYS = {"your-api-key", "sk-ant-xxx", "<your-api-key>"}
BOOLEANS = {"true": True, "1": True, "false": False, "0": False}
PROTOCOL_ERROR = "MODEL_PROTOCOL 只能是 anthropic、openai 或 openai_responses"


class ConfigError(ValueError):
    pass


CREDENTIAL_NAMES = {
    "anthropic": ("LLM_API_KEY", "ANTHROPIC_API_KEY"),
    "openai": ("LLM_API_KEY", "OPENAI_API_KEY"),
    "openai_responses": ("LLM_API_KEY", "OPENAI_API_KEY"),
}
BASE_URL_NAMES = {
    "anthropic": ("LLM_BASE_URL", "ANTHROPIC_BASE_URL"),
    "openai": ("LLM_BASE_URL", "OPENAI_BASE_URL"),
    "openai_responses": ("LLM_BASE_URL", "OPENAI_BASE_URL"),
}
TOKEN_NAMES = {
    "anthropic": ("LLM_AUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN"),
    "openai": ("LLM_AUTH_TOKEN",),
    "openai_responses": ("LLM_AUTH_TOKEN",),
}
MODEL_NAMES = ("LLM_MODEL", "MODEL_ID")


@dataclass(frozen=True)
class ModelConnection:
    protocol: str
    model: str
    api_key: str = field(default="", repr=False)
    auth_token: str = field(default="", repr=False)
    base_url: str | None = None
    fallback_model: str | None = None
    evaluator_model: str | None = None
    proxy_url: str | None = field(default=None, repr=False)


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
    enable_web: bool = False
    mimo_search_api_key: str = field(default="", repr=False)
    web_search_model: str = "mimo-v2.6-flash"
    web_search_max_keywords: int = 1
    web_timeout: float = 30
    web_search_provider: str = "mimo"
    tavily_api_key: str = field(default="", repr=False)
    tavily_search_depth: str = "basic"
    tavily_usd_per_credit: str | None = None
    amap_maps_api_key: str = field(default="", repr=False)
    context7_api_key: str = field(default="", repr=False)
    proxy_url: str | None = field(default=None, repr=False)
    named_model: bool = False
    require_verification: bool = False
    trace_payloads: bool = False

    def validate(self, *, require_credentials: bool = True) -> None:
        if not self.workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{self.workspace}")
        if self.protocol not in PROTOCOLS:
            raise ConfigError(PROTOCOL_ERROR)
        if self.max_turns < 1 or self.goal_block_cap < 1 or self.api_timeout <= 0:
            raise ConfigError("MAX_TURNS、GOAL_STOP_BLOCK_CAP 和 API_TIMEOUT 必须大于 0")
        if not math.isfinite(self.web_timeout) or self.web_timeout <= 0 or not 1 <= self.web_search_max_keywords <= 3:
            raise ConfigError("WEB_TIMEOUT 必须为有限正数，WEB_SEARCH_MAX_KEYWORDS 必须为 1 到 3")
        if self.web_search_provider not in {"mimo", "tavily"}:
            raise ConfigError("WEB_SEARCH_PROVIDER 只能是 mimo 或 tavily")
        if self.tavily_search_depth not in {"basic", "advanced"}:
            raise ConfigError("TAVILY_SEARCH_DEPTH 只能是 basic 或 advanced")
        if self.tavily_usd_per_credit is not None:
            try:
                rate = Decimal(self.tavily_usd_per_credit)
                if not rate.is_finite() or rate <= 0:
                    raise ValueError("invalid rate")
            except (InvalidOperation, ValueError, TypeError):
                raise ConfigError("TAVILY_USD_PER_CREDIT 必须为有限正数，或留空表示未知") from None
        if self.enable_web and self.web_search_provider == "mimo" and self.web_search_model not in {"mimo-v2.6-flash", "mimo-v2.6-pro", "mimo-v2.6-pro-ultraspeed"}:
            raise ConfigError("WEB_SEARCH_MODEL 必须是 MiMo 支持联网搜索的模型")
        if require_credentials and (not self.model or not (self.api_key or self.auth_token)):
            raise ConfigError("请在 .env 或环境变量中设置 LLM_MODEL（兼容 MODEL_ID）"
                              "和 LLM_API_KEY（兼容 ANTHROPIC_API_KEY / OPENAI_API_KEY）"
                              "或 LLM_AUTH_TOKEN（兼容 ANTHROPIC_AUTH_TOKEN）")
        if require_credentials and (self.api_key in PLACEHOLDER_KEYS or self.auth_token in PLACEHOLDER_KEYS
                                    or self.model == "your-model-id"):
            raise ConfigError("请将 .env 中的示例 API key 和模型名替换为你自己的配置")

    @classmethod
    def load(cls, workspace: Path, env_file: Path | None = None, *,
             model_connection: ModelConnection | None = None) -> "Settings":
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

        named_model = model_connection is not None
        if model_connection is None:
            protocol = (values.get("MODEL_PROTOCOL") or "").strip().lower() or "anthropic"
            if protocol not in PROTOCOLS:
                raise ConfigError(PROTOCOL_ERROR)
            model_connection = ModelConnection(
                protocol=protocol,
                model=pick(MODEL_NAMES) or "",
                api_key=pick(CREDENTIAL_NAMES[protocol]) or "",
                auth_token=pick(TOKEN_NAMES[protocol]) or "",
                base_url=pick(BASE_URL_NAMES[protocol]),
                fallback_model=pick(("FALLBACK_MODEL_ID",)),
                evaluator_model=pick(("GOAL_EVALUATOR_MODEL_ID",)),
            )
        try:
            return cls(
                workspace=workspace.resolve(),
                protocol=model_connection.protocol,
                model=model_connection.model,
                api_key=model_connection.api_key,
                auth_token=model_connection.auth_token,
                base_url=model_connection.base_url,
                fallback_model=model_connection.fallback_model,
                evaluator_model=model_connection.evaluator_model,
                proxy_url=model_connection.proxy_url,
                named_model=named_model,
                max_turns=int(pick(("MAX_TURNS",)) or 40),
                goal_block_cap=int(pick(("GOAL_STOP_BLOCK_CAP",)) or 8),
                api_timeout=float(pick(("API_TIMEOUT",)) or 120),
                enable_memory=boolean("ENABLE_MEMORY", True),
                keep_reasoning=boolean("LLM_KEEP_REASONING", True),
                enable_web=boolean("ENABLE_WEB", False),
                mimo_search_api_key=pick(("MIMO_SEARCH_API_KEY",)) or "",
                web_search_model=pick(("WEB_SEARCH_MODEL",)) or "mimo-v2.6-flash",
                web_search_max_keywords=int(pick(("WEB_SEARCH_MAX_KEYWORDS",)) or 1),
                web_timeout=float(pick(("WEB_TIMEOUT",)) or 30),
                web_search_provider=(pick(("WEB_SEARCH_PROVIDER",)) or "mimo").strip().lower(),
                tavily_api_key=pick(("TAVILY_API_KEY",)) or "",
                tavily_search_depth=(pick(("TAVILY_SEARCH_DEPTH",)) or "basic").strip().lower(),
                tavily_usd_per_credit=pick(("TAVILY_USD_PER_CREDIT",)),
                amap_maps_api_key=(pick(("AMAP_MAPS_API_KEY",)) or "").strip(),
                context7_api_key=(pick(("CONTEXT7_API_KEY",)) or "").strip(),
            )
        except ConfigError:
            raise
        except (ValueError, TypeError):
            raise ConfigError("配置格式错误，请检查轮数、超时和 ENABLE_MEMORY / LLM_KEEP_REASONING") from None
