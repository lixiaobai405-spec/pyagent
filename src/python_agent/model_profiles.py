"""Load named model connections from the project and agent home."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import SplitResult, urlsplit

from dotenv import dotenv_values

from .config import ConfigError, ModelConnection, PLACEHOLDER_KEYS, PROTOCOLS, Settings
from .infrastructure.agent_home import AgentHome, SOURCE_ROOT, StorageError, checked_path


OPENAI_BASE_URL = "https://api.openai.com/v1"
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DNS_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
AUTHORITY = re.compile(rf"(?:{DNS_LABEL}(?:\.{DNS_LABEL})*\.?|\[[A-Fa-f0-9:.]+\])(?::[0-9]+)?")
MODEL_ROOT = SOURCE_ROOT / "model"
PROVIDER_LABELS = {"openai": "OpenAI", "mimo": "MiMo", "deepseek": "DeepSeek"}
CONNECTION_FIELDS = {"protocol", "base_url", "credential", "proxy_url"}


@dataclass(frozen=True)
class ModelProfile:
    """Public fields used to display and match a named model."""

    alias: str
    provider: str
    protocol: str
    model: str
    base_url: str
    uses_proxy: bool = False


@dataclass(frozen=True)
class CatalogIssue:
    alias: str | None
    provider: str | None
    message: str


@dataclass(frozen=True)
class CatalogView:
    profiles: dict[str, ModelProfile]
    issues: tuple[CatalogIssue, ...]


@dataclass(frozen=True)
class _CredentialReference:
    name: str
    kind: str
    path: Path | None
    location: str


@dataclass(frozen=True)
class _ValidatedModel:
    profile: ModelProfile
    proxy_url: str | None = field(repr=False)
    credential: _CredentialReference = field(repr=False)
    fallback_model: str | None
    evaluator_model: str | None


def _read_toml(path: Path) -> dict:
    with checked_path(path).open("rb") as file:
        return tomllib.load(file)


def _anchor_credential(record, directory: Path):
    if not isinstance(record, dict) or not isinstance(record.get("credential"), dict):
        return record
    credential = record["credential"]
    file = credential.get("file")
    if isinstance(file, str) and file.strip() and file.isprintable() and not Path(file).anchor:
        return {**record, "credential": {**credential, "file": str(directory / file)}}
    return record


def _directory_catalog():
    records, connections, issues = {}, {}, []
    for provider in PROVIDER_LABELS:
        path = MODEL_ROOT / provider / "models.toml"
        try:
            content = _read_toml(path)
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError, StorageError, tomllib.TOMLDecodeError):
            issues.append(CatalogIssue(None, provider, f"无法读取 model/{provider}/models.toml。"))
            continue
        models, providers = content.get("models"), content.get("providers")
        if not isinstance(models, dict) or not isinstance(providers, dict) or set(providers) != {provider}:
            issues.append(CatalogIssue(None, provider, f"model/{provider}/models.toml 需要本厂商的连接与模型配置表。"))
            continue
        connections[provider] = _anchor_credential(providers[provider], path.parent)
        for alias, record in models.items():
            safe_alias = alias if ALIAS.fullmatch(alias) else None
            if alias in records or _known_provider(record) != provider:
                issues.append(CatalogIssue(safe_alias, provider, "厂商目录中的模型简称重复或 provider 与目录不匹配。"))
                continue
            records[alias] = _anchor_credential(record, path.parent)
    return records, connections, issues


def _read_catalog(home: AgentHome) -> tuple[dict[str, object], object, list[CatalogIssue]]:
    bundled, connections, issues = _directory_catalog()
    try:
        content = _read_toml(home.root / "models.toml")
    except FileNotFoundError:
        if bundled or connections or issues:
            return bundled, connections, issues
        raise ConfigError("用户数据目录缺少模型清单 models.toml。") from None
    except (OSError, UnicodeError, StorageError, tomllib.TOMLDecodeError):
        raise ConfigError("无法读取模型清单 models.toml，请检查路径和 TOML 格式。") from None
    records = content.get("models", {} if bundled or connections else None)
    if not isinstance(records, dict):
        raise ConfigError("模型清单 models.toml 中需要 [models] 配置表。")
    overrides = content.get("providers", {})
    if not isinstance(overrides, dict):
        return {**bundled, **records}, overrides, issues
    for provider, override in overrides.items():
        base = connections.get(provider)
        connections[provider] = {**base, **override} if isinstance(base, dict) and isinstance(override, dict) else override
    return {**bundled, **records}, connections, issues


def _profile_error(alias: str, field: str, message: str) -> ConfigError:
    return ConfigError(f"模型 {alias} 的 {field} {message}")


def _url(value: object, schemes: tuple[str, ...]) -> SplitResult | None:
    if (not isinstance(value, str) or not value.isprintable()
            or any(character.isspace() or character in "\\?#" for character in value)):
        return None
    try:
        parts = urlsplit(value)
        host_and_port = parts.netloc.rsplit("@", 1)[-1]
        if (parts.scheme in schemes and AUTHORITY.fullmatch(host_and_port)
                and (parts.port is None or 1 <= parts.port <= 65535)):
            return parts
    except ValueError:
        pass
    return None


def _model_id(alias: str, field: str, value: object) -> str:
    if not isinstance(value, str) or not MODEL_ID.fullmatch(value) or value == "your-model-id":
        raise _profile_error(alias, field, "需要有效的模型 ID。")
    return value


def _known_provider(record: object) -> str | None:
    provider = record.get("provider") if isinstance(record, dict) else None
    return provider if isinstance(provider, str) and provider in PROVIDER_LABELS else None


def _connection_record(alias: str, provider: str, record: dict[str, object],
                       providers: object) -> tuple[dict[str, object], str]:
    if CONNECTION_FIELDS.intersection(record):
        return record, ""

    if providers is not None and not isinstance(providers, dict):
        raise _profile_error(alias, "providers", "需要使用配置表。")
    location = f"providers.{provider}"
    connection = providers.get(provider) if isinstance(providers, dict) else None
    if not isinstance(connection, dict):
        raise _profile_error(alias, location, "需要提供共享连接配置表。")
    for field_name in ("provider", "model", "fallback_model", "evaluator_model"):
        if field_name in connection:
            raise _profile_error(alias, f"{location}.{field_name}", "应写在模型条目中。")
    if connection.keys() - CONNECTION_FIELDS:
        raise _profile_error(alias, location, "只支持 protocol、base_url、credential 和 proxy_url 连接字段。")
    return connection, f"{location}."


def _public_profile(alias: str, provider: str, model: str, connection: dict[str, object],
                    prefix: str) -> ModelProfile:
    protocol = connection.get("protocol")
    supported = {"openai": ("openai_responses",), "deepseek": ("openai",)}.get(provider, PROTOCOLS)
    if not isinstance(protocol, str) or protocol not in supported:
        raise _profile_error(alias, f"{prefix}protocol", f"只能是 {'、'.join(supported)}。")
    base_url = connection.get("base_url")
    if provider == "openai":
        if base_url not in (OPENAI_BASE_URL, OPENAI_BASE_URL + "/"):
            raise _profile_error(alias, f"{prefix}base_url", "必须使用 OpenAI 官方 HTTPS 端点。")
        base_url = OPENAI_BASE_URL
    else:
        parts = _url(base_url, ("https",))
        if not isinstance(base_url, str) or parts is None or "@" in parts.netloc:
            raise _profile_error(alias, f"{prefix}base_url", "需要有效且不含凭据的 HTTPS 端点。")
        if parts.hostname.rstrip(".").lower() == "api.openai.com":
            raise _profile_error(alias, f"{prefix}base_url", "OpenAI 官方端点需要使用 openai 配置。")
    return ModelProfile(alias, provider, protocol, model, base_url, uses_proxy="proxy_url" in connection)


def _proxy(profile: ModelProfile, record: dict[str, object], prefix: str) -> str | None:
    proxy_url = record.get("proxy_url")
    if "proxy_url" not in record:
        return None
    parts = _url(proxy_url, ("http", "https"))
    if (not isinstance(proxy_url, str) or parts is None or parts.path not in ("", "/")
            or parts.netloc.count("@") > 1
            or ("@" in parts.netloc and not parts.username)):
        raise _profile_error(profile.alias, f"{prefix}proxy_url", "需要有效的 HTTP 或 HTTPS 代理地址。")
    return proxy_url


def _credential_reference(profile: ModelProfile, source: object, location: str) -> _CredentialReference:
    alias = profile.alias
    if not isinstance(source, dict) or source.keys() - {"env", "file", "kind"}:
        raise _profile_error(alias, location, "需要指定 env，并可选指定 file 和 kind。")
    name = source.get("env")
    if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
        raise _profile_error(alias, f"{location}.env", "需要有效的环境变量名。")
    kind = source.get("kind", "api_key")
    if kind != "api_key" and not (kind == "auth_token" and profile.provider == "mimo"
                                  and profile.protocol == "anthropic"):
        raise _profile_error(alias, f"{location}.kind", "需要 api_key，MiMo 的 Anthropic 协议也支持 auth_token。")

    path = None
    if "file" in source:
        value = source["file"]
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise _profile_error(alias, f"{location}.file", "需要有效的文件路径。")
        path = Path(value)
        if path.anchor and not path.is_absolute():
            raise _profile_error(alias, f"{location}.file", "需要完整绝对路径或普通相对路径。")
    return _CredentialReference(name, kind, path, location)


def _normalize_model(alias: str, record: object, providers: object) -> _ValidatedModel:
    if not ALIAS.fullmatch(alias):
        raise ConfigError("models.toml 中的模型简称只能使用字母、数字、连字符和下划线，且需以字母或数字开头。")
    if not isinstance(record, dict):
        raise _profile_error(alias, "配置", "需要使用配置表。")
    provider = _known_provider(record)
    if provider is None:
        raise _profile_error(alias, "provider", f"只能是 {'、'.join(PROVIDER_LABELS)}。")
    connection, prefix = _connection_record(alias, provider, record, providers)
    required = ("protocol", "base_url", "credential")
    missing = [f"{prefix}{name}" for name in required if name not in connection]
    if missing:
        raise ConfigError(f"模型 {alias} 缺少连接字段 {'、'.join(missing)}。")

    model = _model_id(alias, "model", record.get("model"))
    profile = _public_profile(alias, provider, model, connection, prefix)
    proxy_url = _proxy(profile, connection, prefix)
    credential = _credential_reference(profile, connection.get("credential"), f"{prefix}credential")
    fallback_model = (_model_id(alias, "fallback_model", record["fallback_model"])
                      if "fallback_model" in record else None)
    evaluator_model = (_model_id(alias, "evaluator_model", record["evaluator_model"])
                       if "evaluator_model" in record else None)
    return _ValidatedModel(profile, proxy_url, credential, fallback_model, evaluator_model)


def inspect_model_catalog(home: AgentHome) -> CatalogView:
    """Read public identities and local configuration errors without resolving credentials."""
    records, providers, issues = _read_catalog(home)
    profiles = {}
    for alias, record in records.items():
        try:
            profiles[alias] = _normalize_model(alias, record, providers).profile
        except ConfigError as error:
            safe_alias = alias if ALIAS.fullmatch(alias) else None
            issues.append(CatalogIssue(safe_alias, _known_provider(record), str(error)))
    return CatalogView(profiles, tuple(issues))


def load_model_catalog(home: AgentHome) -> dict[str, ModelProfile]:
    """Read the valid public identities from the current model catalog."""
    return inspect_model_catalog(home).profiles


def _read_credential(home: AgentHome, alias: str, source: _CredentialReference) -> tuple[str, str]:
    if source.path is not None:
        path = home.root / source.path
        try:
            if not path.is_file():
                raise _profile_error(alias, f"{source.location}.file", "找不到可读取的凭据文件。")
            with path.open(encoding="utf-8-sig") as file:
                credential = dotenv_values(stream=file, interpolate=False).get(source.name)
        except (OSError, UnicodeError):
            raise _profile_error(alias, f"{source.location}.file", "无法读取凭据文件。") from None
    else:
        credential = os.environ.get(source.name)
    credential = (credential or "").strip()
    if not credential or not credential.isprintable() or credential in PLACEHOLDER_KEYS:
        raise _profile_error(alias, source.location, "指定来源缺少有效凭据。")
    return (credential, "") if source.kind == "api_key" else ("", credential)


def resolve_model_settings(home: AgentHome, alias: str, workspace: Path,
                           env_file: Path | None = None) -> Settings:
    """Resolve one selection and load the launch file's shared runtime settings."""
    if not isinstance(alias, str) or not ALIAS.fullmatch(alias):
        raise ConfigError("模型简称格式无效。")
    records, providers, _ = _read_catalog(home)
    if alias not in records:
        raise ConfigError("models.toml 中找不到指定的模型简称。")
    selected = _normalize_model(alias, records[alias], providers)
    profile = selected.profile
    api_key, auth_token = _read_credential(home, alias, selected.credential)
    connection = ModelConnection(
        protocol=profile.protocol,
        model=profile.model,
        api_key=api_key,
        auth_token=auth_token,
        base_url=profile.base_url,
        fallback_model=selected.fallback_model,
        evaluator_model=selected.evaluator_model,
        proxy_url=selected.proxy_url,
    )
    return Settings.load(workspace, env_file, model_connection=connection)
