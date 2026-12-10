import os
from pathlib import Path
import traceback

import pytest

from python_agent.config import ConfigError
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.model_profiles import inspect_model_catalog, load_model_catalog, resolve_model_settings


OPENAI_PROFILE = '''
[models.openai-luna]
provider = "openai"
protocol = "openai_responses"
model = "gpt-6-luna"
base_url = "https://api.openai.com/v1"
proxy_url = "http://proxy-user:offline-proxy-secret@127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }
'''

MIMO_PROFILE = '''
[models.mimo]
provider = "mimo"
protocol = "anthropic"
model = "mimo-v2.6-flash"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { file = "credentials.env", env = "LLM_AUTH_TOKEN", kind = "auth_token" }
fallback_model = "mimo-fallback"
evaluator_model = "mimo-evaluator"
'''

OPENAI_CONNECTION = '''
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }
'''

SHARED_OPENAI_MODEL = '''
[models.openai-sol-62]
provider = "openai"
model = "gpt-6.2-sol"
'''

SHARED_OPENAI_MODELS = SHARED_OPENAI_MODEL + '''
[models.openai-astra-62]
provider = "openai"
model = "gpt-6.2-astra"
fallback_model = "offline-fallback"
evaluator_model = "offline-evaluator"

[models.openai-terra-61]
provider = "openai"
model = "gpt-6.1-terra"

[models.openai-sol-61]
provider = "openai"
model = "gpt-6.1-sol"
'''

MIMO_CONNECTION = '''
[providers.mimo]
protocol = "anthropic"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { file = "credentials.env", env = "LLM_AUTH_TOKEN", kind = "auth_token" }
'''

SHARED_MIMO_MODEL = '''
[models.mimo-flash]
provider = "mimo"
model = "mimo-v2.6-flash"
'''


@pytest.fixture
def home(tmp_path):
    home = AgentHome(tmp_path / "data")
    home.root.mkdir()
    return home


def write_catalog(home, content):
    (home.root / "models.toml").write_text(content, encoding="utf-8")


def test_shared_openai_and_inline_mimo_can_coexist(home, tmp_path, monkeypatch):
    write_catalog(home, OPENAI_CONNECTION + SHARED_OPENAI_MODELS + MIMO_PROFILE)
    (home.root / "credentials.env").write_text("LLM_AUTH_TOKEN=offline-mimo\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai")

    ids = {
        "openai-sol-62": "gpt-6.2-sol",
        "openai-astra-62": "gpt-6.2-astra",
        "openai-terra-61": "gpt-6.1-terra",
        "openai-sol-61": "gpt-6.1-sol",
    }
    public = load_model_catalog(home)
    assert list(public) == [*ids, "mimo"]
    for alias, model_id in ids.items():
        settings = resolve_model_settings(home, alias, tmp_path)
        assert public[alias].model == settings.model == model_id
        assert (settings.protocol, settings.base_url) == ("openai_responses", "https://api.openai.com/v1")
        assert (settings.proxy_url, settings.api_key) == ("http://127.0.0.1:7890", "offline-openai")
        per_model = ("offline-fallback", "offline-evaluator") if alias == "openai-astra-62" else (None, None)
        assert (settings.fallback_model, settings.evaluator_model) == per_model
    mimo = resolve_model_settings(home, "mimo", tmp_path)
    assert (mimo.protocol, mimo.base_url) == ("anthropic", "https://api.xiaomimimo.com/anthropic")
    assert mimo.auth_token == "offline-mimo" and mimo.proxy_url is None


def test_named_openai_preserves_runtime_settings(home, tmp_path, monkeypatch):
    write_catalog(home, OPENAI_PROFILE)
    dotenv = tmp_path / "launch.env"
    dotenv.write_text(
        "MODEL_PROTOCOL=anthropic\nLLM_MODEL=file-model\nLLM_API_KEY=file-model-key\n"
        "LLM_BASE_URL=https://file.example\nOPENAI_API_KEY=file-openai-key\nAPI_TIMEOUT=17\n"
        "GOAL_EVALUATOR_MODEL_ID=file-evaluator\nFALLBACK_MODEL_ID=file-fallback\n"
        "MIMO_SEARCH_API_KEY=file-search-key\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MODEL_PROTOCOL", "obsolete-protocol")
    monkeypatch.setenv("LLM_MODEL", "process-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://process.example")
    monkeypatch.setenv("LLM_API_KEY", "process-model-key")
    monkeypatch.setenv("LLM_AUTH_TOKEN", "process-model-token")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai-key")

    settings = resolve_model_settings(home, "openai-luna", tmp_path, dotenv)

    assert (settings.protocol, settings.model) == ("openai_responses", "gpt-6-luna")
    assert (settings.api_key, settings.auth_token) == ("offline-openai-key", "")
    assert settings.base_url == "https://api.openai.com/v1"
    assert settings.proxy_url == "http://proxy-user:offline-proxy-secret@127.0.0.1:7890"
    assert settings.api_timeout == 17
    assert settings.named_model
    assert settings.evaluator_model is None
    assert settings.fallback_model is None
    assert settings.mimo_search_api_key == "file-search-key"
    assert os.environ["MODEL_PROTOCOL"] == "obsolete-protocol"
    assert os.environ["LLM_API_KEY"] == "process-model-key"
    assert "offline-openai-key" not in repr(settings)
    assert "offline-proxy-secret" not in repr(settings)


@pytest.mark.parametrize("absolute", [False, True])
def test_named_mimo_uses_only_the_selected_credential_file(home, tmp_path, monkeypatch, absolute):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    credential_file = home.root / "credentials.env"
    credential_file.write_text("LLM_AUTH_TOKEN=offline-file-token\n", encoding="utf-8")
    if absolute:
        write_catalog(home, MIMO_PROFILE.replace("credentials.env", credential_file.as_posix()))
    else:
        write_catalog(home, MIMO_PROFILE)
    (workspace / "credentials.env").write_text("LLM_AUTH_TOKEN=wrong-file-token\n", encoding="utf-8")
    monkeypatch.setenv("LLM_AUTH_TOKEN", "wrong-process-token")
    monkeypatch.setenv("LLM_API_KEY", "wrong-process-key")

    settings = resolve_model_settings(home, "mimo", workspace)

    assert settings.workspace == workspace
    assert (settings.api_key, settings.auth_token) == ("", "offline-file-token")
    assert settings.proxy_url is None
    assert (settings.fallback_model, settings.evaluator_model) == ("mimo-fallback", "mimo-evaluator")
    assert "offline-file-token" not in repr(settings)


def test_workspaces_share_the_catalog_and_read_edits(home, tmp_path, monkeypatch):
    write_catalog(home, OPENAI_PROFILE)
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai-key")
    first_workspace = tmp_path / "first"
    second_workspace = tmp_path / "second"
    first_workspace.mkdir()
    second_workspace.mkdir()

    first = resolve_model_settings(home, "openai-luna", first_workspace)
    second = resolve_model_settings(home, "openai-luna", second_workspace)
    write_catalog(home, OPENAI_PROFILE.replace("gpt-6-luna", "offline-model-updated"))

    assert (first.workspace, second.workspace) == (first_workspace, second_workspace)
    assert first.model == second.model == "gpt-6-luna"
    assert resolve_model_settings(home, "openai-luna", first_workspace).model == "offline-model-updated"
    assert load_model_catalog(home)["openai-luna"].model == "offline-model-updated"


def test_public_catalog_does_not_read_or_require_credentials(home, monkeypatch):
    write_catalog(home, OPENAI_PROFILE + MIMO_PROFILE)

    def unexpected_read(*args, **kwargs):
        pytest.fail("Listing models must never read a credential file")

    monkeypatch.setattr("python_agent.model_profiles.dotenv_values", unexpected_read)
    public = load_model_catalog(home)

    assert list(public) == ["openai-luna", "mimo"]
    assert (public["mimo"].alias, public["mimo"].provider, public["mimo"].protocol) == ("mimo", "mimo", "anthropic")
    assert public["mimo"].base_url == "https://api.xiaomimimo.com/anthropic"
    assert "offline-proxy-secret" not in repr(public)
    assert "credentials.env" not in repr(public)
    assert "OPENAI_API_KEY" not in repr(public)


def test_shared_mimo_reads_its_credential_file_only_when_selected(home, tmp_path, monkeypatch):
    write_catalog(home, MIMO_CONNECTION + SHARED_MIMO_MODEL + OPENAI_CONNECTION + SHARED_OPENAI_MODEL)
    credential_file = home.root / "credentials.env"
    credential_file.write_text("LLM_AUTH_TOKEN=offline-mimo\n", encoding="utf-8")
    monkeypatch.setenv("LLM_AUTH_TOKEN", "other-source")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai")
    opened_credentials = []
    open_path = Path.open

    def track_credentials(path, *args, **kwargs):
        if path == credential_file:
            opened_credentials.append(path)
        return open_path(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track_credentials)
    view = inspect_model_catalog(home)
    assert list(view.profiles) == ["mimo-flash", "openai-sol-62"]
    assert view.issues == ()
    assert resolve_model_settings(home, "openai-sol-62", tmp_path).api_key == "offline-openai"
    assert opened_credentials == []

    mimo = resolve_model_settings(home, "mimo-flash", tmp_path)

    assert (mimo.auth_token, mimo.proxy_url) == ("offline-mimo", None)
    assert opened_credentials == [credential_file]


def test_catalog_issues_are_local_to_the_models_using_a_broken_connection(home, tmp_path, monkeypatch):
    bad_connection = OPENAI_CONNECTION.replace("127.0.0.1:7890", "user:offline-secret@127.0.0.1:90000")
    write_catalog(home, bad_connection + SHARED_OPENAI_MODELS + MIMO_PROFILE + OPENAI_PROFILE)
    (home.root / "credentials.env").write_text("LLM_AUTH_TOKEN=offline-mimo\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai")

    view = inspect_model_catalog(home)

    assert list(view.profiles) == ["mimo", "openai-luna"]
    assert load_model_catalog(home) == view.profiles
    assert [(issue.alias, issue.provider) for issue in view.issues] == [
        ("openai-sol-62", "openai"), ("openai-astra-62", "openai"),
        ("openai-terra-61", "openai"), ("openai-sol-61", "openai"),
    ]
    assert all("providers.openai.proxy_url" in issue.message for issue in view.issues)
    assert "offline-secret" not in repr(view)
    assert resolve_model_settings(home, "mimo", tmp_path).auth_token == "offline-mimo"
    assert resolve_model_settings(home, "openai-luna", tmp_path).api_key == "offline-openai"
    with pytest.raises(ConfigError, match=r"openai-sol-62.*providers\.openai\.proxy_url") as caught:
        resolve_model_settings(home, "openai-sol-62", tmp_path)
    assert "offline-secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("catalog", "field"),
    [
        (SHARED_OPENAI_MODEL, "providers.openai"),
        ("providers = []\n" + SHARED_OPENAI_MODEL, "providers"),
        ("providers.openai = 9\n" + SHARED_OPENAI_MODEL, "providers.openai"),
        (OPENAI_CONNECTION + 'model = "offline-secret"\n' + SHARED_OPENAI_MODEL, "providers.openai.model"),
        (OPENAI_CONNECTION + SHARED_OPENAI_MODEL + 'proxy_url = "http://proxy.local:7890"\n', "protocol"),
        (OPENAI_CONNECTION + SHARED_OPENAI_MODEL + 'fallback_model = "bad model"\n', "fallback_model"),
        (OPENAI_CONNECTION.replace('env = "OPENAI_API_KEY"', 'env = "bad offline-secret"') + SHARED_OPENAI_MODEL,
         "providers.openai.credential.env"),
    ],
)
def test_invalid_shared_models_report_the_field_without_using_other_sources(home, tmp_path, catalog, field):
    write_catalog(home, catalog + OPENAI_PROFILE)
    view = inspect_model_catalog(home)

    assert list(view.profiles) == ["openai-luna"]
    issue, = view.issues
    assert (issue.alias, issue.provider) == ("openai-sol-62", "openai")
    assert field in issue.message
    assert "offline-secret" not in issue.message
    with pytest.raises(ConfigError) as caught:
        resolve_model_settings(home, "openai-sol-62", tmp_path)
    assert str(caught.value) == issue.message


def test_catalog_does_not_echo_unsafe_aliases_or_unknown_providers(home):
    write_catalog(home, '''
models.not-a-table = 1
models."unsafe offline-secret" = { provider = "mimo" }
models.unknown-provider = { provider = "offline-secret" }
''' + OPENAI_PROFILE)

    view = inspect_model_catalog(home)

    assert list(view.profiles) == ["openai-luna"]
    assert [(issue.alias, issue.provider) for issue in view.issues] == [
        ("not-a-table", None), (None, "mimo"), ("unknown-provider", None),
    ]
    assert "offline-secret" not in repr(view)
    assert "配置表" in view.issues[0].message
    assert "简称" in view.issues[1].message
    assert "provider" in view.issues[2].message


@pytest.mark.parametrize("catalog", [None, "[models.offline-secret", "models = []", "unrelated = true"])
def test_unreadable_catalog_has_one_sanitized_file_error(home, catalog):
    if catalog is not None:
        write_catalog(home, catalog)
    with pytest.raises(ConfigError, match="models.toml") as caught:
        inspect_model_catalog(home)
    assert "offline-secret" not in "".join(traceback.format_exception(caught.value))


def test_openai_endpoint_cannot_be_selected_as_mimo(home, tmp_path):
    write_catalog(home, MIMO_PROFILE.replace("https://api.xiaomimimo.com/anthropic", "https://api.openai.com/v1"))
    with pytest.raises(ConfigError, match="OpenAI 官方端点需要使用 openai"):
        resolve_model_settings(home, "mimo", tmp_path)


@pytest.mark.parametrize(
    ("catalog", "alias", "error"),
    [
        (None, "openai-luna", "models.toml"),
        ("[models.offline-secret", "openai-luna", "models.toml"),
        ("models = []", "openai-luna", "models.toml"),
        (OPENAI_PROFILE, "bad alias", "简称"),
        (OPENAI_PROFILE, "missing", "简称"),
    ],
)
def test_catalog_errors_are_local_and_do_not_expose_file_content(home, tmp_path, catalog, alias, error):
    if catalog is not None:
        write_catalog(home, catalog)
    with pytest.raises(ConfigError, match=error) as caught:
        resolve_model_settings(home, alias, tmp_path)
    assert "offline-secret" not in "".join(traceback.format_exception(caught.value))


def test_catalog_rejects_a_hard_link(home, tmp_path):
    outside = tmp_path / "outside.toml"
    outside.write_text(OPENAI_PROFILE, encoding="utf-8")
    try:
        (home.root / "models.toml").hardlink_to(outside)
    except OSError:
        pytest.skip("The temporary directory does not support hard links")
    with pytest.raises(ConfigError, match="models.toml"):
        load_model_catalog(home)


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ('provider = "openai"', 'provider = "offline-secret"', "provider"),
        ('protocol = "openai_responses"', 'protocol = "openai"', "protocol"),
        ('model = "gpt-6-luna"', 'model = "your-model-id"', "model"),
        ("https://api.openai.com/v1", "https://api.openai.com.offline-secret/v1", "base_url"),
        ("127.0.0.1:7890", "127.0.0.1:90000", "proxy_url"),
        ("127.0.0.1:7890", "-host:7890", "proxy_url"),
        ("127.0.0.1:7890", "proxy.example:7890?offline-secret", "proxy_url"),
        ("http://proxy-user", "socks5://proxy-user", "proxy_url"),
        ('credential = { env = "OPENAI_API_KEY" }', 'credential = { api_key = "offline-secret" }', "credential"),
        ('env = "OPENAI_API_KEY"', 'env = "OPENAI_API_KEY", kind = "auth_token"', "credential.kind"),
    ],
)
def test_invalid_selected_model_reports_alias_and_field_without_secret(home, tmp_path, old, new, field):
    write_catalog(home, OPENAI_PROFILE.replace(old, new))
    with pytest.raises(ConfigError, match=rf"openai-luna.*{field}") as caught:
        resolve_model_settings(home, "openai-luna", tmp_path)
    error = "".join(traceback.format_exception(caught.value))
    assert "offline-secret" not in error
    assert "offline-proxy-secret" not in error


def test_vendor_credentials_and_proxy_overlay_keep_their_source_directory(home, model_directory, tmp_path):
    vendor = model_directory / "openai"
    vendor.mkdir(parents=True)
    connection = OPENAI_CONNECTION.replace('proxy_url = "http://127.0.0.1:7890"\n', "").replace(
        'credential = { env = "OPENAI_API_KEY" }',
        'credential = { file = ".env", env = "OPENAI_API_KEY" }',
    )
    (vendor / "models.toml").write_text(connection + SHARED_OPENAI_MODEL, encoding="utf-8")
    assert not inspect_model_catalog(home).profiles["openai-sol-62"].uses_proxy
    (vendor / ".env").write_text("OPENAI_API_KEY=offline-vendor-key\n", encoding="utf-8")
    (home.root / ".env").write_text("OPENAI_API_KEY=offline-home-key\n", encoding="utf-8")
    write_catalog(home, '[providers.openai]\nproxy_url = "http://proxy.example:8080"\n')
    selected = resolve_model_settings(home, "openai-sol-62", tmp_path)
    assert (selected.api_key, selected.proxy_url) == ("offline-vendor-key", "http://proxy.example:8080")
    assert inspect_model_catalog(home).profiles["openai-sol-62"].uses_proxy

    write_catalog(home, '[providers.openai]\ncredential = { file = ".env", env = "OPENAI_API_KEY" }\n')
    selected = resolve_model_settings(home, "openai-sol-62", tmp_path)
    assert (selected.api_key, selected.proxy_url) == ("offline-home-key", None)


def test_bad_vendor_file_is_reported_without_breaking_other_models(home, model_directory):
    vendor = model_directory / "deepseek"
    vendor.mkdir(parents=True)
    (vendor / "models.toml").write_text("[offline-secret", encoding="utf-8")
    write_catalog(home, OPENAI_PROFILE)

    view = inspect_model_catalog(home)
    assert list(view.profiles) == ["openai-luna"]
    issue, = view.issues
    assert issue.provider == "deepseek" and "offline-secret" not in issue.message


def test_named_env_credential_does_not_fall_back_to_launch_file(home, tmp_path):
    write_catalog(home, OPENAI_PROFILE)
    dotenv = tmp_path / "launch.env"
    dotenv.write_text("OPENAI_API_KEY=offline-file-key\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="openai-luna.*credential"):
        resolve_model_settings(home, "openai-luna", tmp_path, dotenv)


def test_named_file_credential_does_not_fall_back_to_process_env(home, tmp_path, monkeypatch):
    write_catalog(home, MIMO_PROFILE)
    (home.root / "credentials.env").write_text("OTHER_KEY=offline-other-key\n", encoding="utf-8")
    monkeypatch.setenv("LLM_AUTH_TOKEN", "offline-env-key")
    with pytest.raises(ConfigError, match="mimo.*credential"):
        resolve_model_settings(home, "mimo", tmp_path)
