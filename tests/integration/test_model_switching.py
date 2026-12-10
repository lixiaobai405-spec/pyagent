from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import FakeClient, response
from python_agent.cli import main
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft


CATALOG = '''
[models.openai-luna]
provider = "openai"
protocol = "openai_responses"
model = "gpt-6-luna"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }

[models.mimo]
provider = "mimo"
protocol = "anthropic"
model = "mimo-v2.6-flash"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { env = "TEST_MIMO_KEY" }
'''

GROUPED_CATALOG = '''
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }

[providers.mimo]
protocol = "anthropic"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { env = "TEST_MIMO_KEY" }

[models.mimo]
provider = "mimo"
model = "mimo-v2.6-flash"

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
'''


@pytest.fixture
def switch_cli(tmp_path, monkeypatch):
    home = AgentHome(tmp_path / "data")
    home.root.mkdir()
    catalog = home.root / "models.toml"
    catalog.write_text(CATALOG, encoding="utf-8")
    env_file = tmp_path / "test.env"
    env_file.write_text("LLM_MODEL=mimo-v2.6-flash\nLLM_API_KEY=offline-default\n"
                        "LLM_BASE_URL=https://api.xiaomimimo.com/anthropic\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai-key")
    monkeypatch.setenv("TEST_MIMO_KEY", "offline-mimo-key")
    base = ["--workspace", str(tmp_path), "--agent-home", str(home.root),
            "--env-file", str(env_file), "--no-memory", "--trace", "off"]
    observed = []
    openai_requests = []

    def anthropic_client(settings):
        observed.append(settings)
        client = FakeClient([response("answer from MiMo")] * 5)
        client.close = lambda: None
        return client

    def openai_client(settings):
        observed.append(settings)

        def complete(**request):
            openai_requests.append(request)
            return {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": "answer from OpenAI"},
            ]}], "usage": {"input_tokens": 19, "output_tokens": 7,
                           "input_tokens_details": {"cached_tokens": 2}}}

        return SimpleNamespace(responses=SimpleNamespace(create=complete), close=lambda: None)

    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=anthropic_client))
    monkeypatch.setitem(PROVIDERS, "openai_responses", replace(PROVIDERS["openai_responses"], create_client=openai_client))

    def interact(inputs, *args):
        choices = iter(inputs)
        monkeypatch.setattr("builtins.input", lambda _prompt: next(choices))
        return main([*base, *args])

    return interact, home, catalog, observed, openai_requests


def test_switch_imports_only_selected_transient_question_and_reopens_original_model(switch_cli, capsys):
    interact, home, catalog, observed, openai_requests = switch_cli
    assert interact(["do not carry", "carry this", "/model", "", "/model use openai-luna",
                     "2", "y", "ask new model", "/quit"]) == 0
    assert [s.model for s in observed] == ["mimo-v2.6-flash", "gpt-6-luna"]
    request, = openai_requests
    assert request["input"] == [
        {"role": "user", "content": "carry this"},
        {"role": "assistant", "content": "answer from MiMo"},
        {"role": "user", "content": "ask new model"},
    ]
    workspace, = home.entries()
    store = ConversationStore(home)
    created, = store.sessions(workspace.id)
    assert created.profile_name == "openai-luna"
    assert created.baseline_at
    catalog.write_text(CATALOG.replace("models.openai-luna", "models.luna-renamed")
                       .replace(":7890", ":7891"), encoding="utf-8")
    assert interact(["/quit"], "--sessions", "continue") == 0
    assert observed[-1].model == "gpt-6-luna"
    assert observed[-1].proxy_url == "http://127.0.0.1:7891"
    assert not observed[-1].enable_memory
    assert interact([], "--sessions", "history", created.id) == 0
    output = capsys.readouterr().out
    assert "切换预览" in output
    assert "重建起点 | 1 条带入问答" in output
    assert "带入 1 | 临时会话第 2 轮" in output
    assert interact([], "--usage", "all", "--details") == 0
    details = capsys.readouterr().out
    assert "gpt-6-luna" in details and "openai_responses" in details
    assert "费用未知" in details


def test_cancel_and_failed_preparation_do_not_publish_target(switch_cli, monkeypatch, capsys):
    interact, home, _, observed, openai_requests = switch_cli

    def fail(_settings):
        raise RuntimeError("confidential connection data")

    monkeypatch.setitem(PROVIDERS, "openai_responses", replace(PROVIDERS["openai_responses"], create_client=fail))
    assert interact(["/model use openai-luna", "", "/model use openai-luna", "y",
                     "old model still works", "/quit"], "--sessions", "new", "original") == 0
    workspace, = home.entries()
    original, = ConversationStore(home).sessions(workspace.id)
    assert original.name == "original"
    assert original.last_turn_id is not None
    assert len(observed) == 1 and not openai_requests
    output = capsys.readouterr().out
    assert "已取消模型切换" in output and "当前会话可继续使用" in output
    assert "confidential connection data" not in output


def test_empty_published_switch_is_latest_without_a_model_request(switch_cli):
    interact, home, _, observed, requests = switch_cli
    assert interact(["/model use openai-luna", "y", "/quit"]) == 0
    workspace, = home.entries()
    newest = ConversationStore(home).latest(workspace.id)
    assert newest.last_turn_id is None and newest.baseline_at is not None
    assert interact(["/quit"], "--sessions", "continue") == 0
    assert [s.model for s in observed] == ["mimo-v2.6-flash", "gpt-6-luna", "gpt-6-luna"]
    assert not requests


def test_identity_ambiguity_requires_a_matching_explicit_choice(switch_cli, capsys):
    interact, home, catalog, observed, _ = switch_cli
    assert interact(["/model use openai-luna", "y", "/quit"]) == 0
    renamed = CATALOG.split("[models.mimo]", 1)[0].replace("models.openai-luna", "models.luna-a")
    catalog.write_text(renamed + renamed.replace("models.luna-a", "models.luna-b"), encoding="utf-8")
    assert interact([], "--sessions", "continue") == 2
    assert "多项模型配置" in capsys.readouterr().err
    assert len(observed) == 2
    assert interact(["/quit"], "--sessions", "continue", "--model", "luna-b") == 0
    workspace, = home.entries()
    assert Path(workspace.root).is_dir()


def test_switch_back_preserves_the_original_saved_origin(switch_cli):
    interact, home, _, observed, _ = switch_cli
    assert interact(["source turn", "/model use openai-luna", "1", "y", "openai turn",
                     "/model use mimo", "1", "y", "/quit"], "--sessions", "new", "source") == 0
    workspace, = home.entries()
    store = ConversationStore(home)
    latest = store.latest(workspace.id)
    origin = next(session for session in store.sessions(workspace.id) if session.name == "source")
    assert latest.profile_name == "mimo"
    imported, = store.baseline(workspace.id, latest.id).entries
    assert imported.source_session_id == origin.id
    assert imported.source_turn_id == origin.last_turn_id
    assert imported.question == "source turn"
    assert [s.api_key for s in observed] == ["offline-default", "offline-openai-key", "offline-mimo-key"]
    assert observed[-1].proxy_url is None


def test_catalog_edit_before_resolution_cannot_mismatch_the_preview(switch_cli, monkeypatch, capsys):
    from python_agent import model_cli

    interact, home, catalog, observed, _ = switch_cli
    read_catalog = model_cli.inspect_model_catalog

    def changing_catalog(agent_home):
        result = read_catalog(agent_home)
        catalog.write_text(CATALOG.replace("gpt-6-luna", "gpt-6-sol"), encoding="utf-8")
        return result

    monkeypatch.setattr(model_cli, "inspect_model_catalog", changing_catalog)
    assert interact(["/model use openai-luna", "/quit"]) == 0
    assert "模型清单在选择期间已更新" in capsys.readouterr().out
    assert [s.model for s in observed] == ["mimo-v2.6-flash"]
    assert not home.entries()


def test_grouped_menu_selects_by_number_and_switches_back_by_alias(switch_cli, capsys):
    interact, home, catalog, observed, requests = switch_cli
    catalog.write_text(GROUPED_CATALOG, encoding="utf-8")
    assert interact(["/model", "2", "y", "/model use mimo", "y", "/quit"]) == 0
    assert [s.model for s in observed] == ["mimo-v2.6-flash", "gpt-6.2-astra", "mimo-v2.6-flash"]
    assert observed[1].proxy_url == "http://127.0.0.1:7890"
    assert observed[2].proxy_url is None
    assert not requests
    output = capsys.readouterr().out
    assert output.index("OpenAI\n") < output.index("MiMo\n")
    assert "2 | openai-astra-62 | gpt-6.2-astra" in output
    assert "5 | mimo | mimo-v2.6-flash" in output
    workspace, = home.entries()
    assert ConversationStore(home).latest(workspace.id).profile_name == "mimo"


def test_grouped_menu_isolates_bad_entries_and_accepts_cancel(switch_cli, capsys):
    interact, home, catalog, observed, requests = switch_cli
    catalog.write_text(GROUPED_CATALOG.replace("http://127.0.0.1:7890", "invalid-proxy"), encoding="utf-8")
    assert interact(["/model", "99", "x", "", "/model use openai-sol-62", "/quit"]) == 0
    output = capsys.readouterr().out
    assert "配置有误" in output and "proxy_url" in output
    assert "invalid-proxy" not in output
    assert "1 | mimo | mimo-v2.6-flash" in output
    assert "请输入列表中的编号" in output
    assert [s.model for s in observed] == ["mimo-v2.6-flash"]
    assert not requests and not home.entries()


def test_model_menu_switches_between_deepseek_direct_and_openai_proxy(
        switch_cli, model_directory, monkeypatch, capsys):
    interact, _, _, observed, _ = switch_cli
    vendor = model_directory / "deepseek"
    vendor.mkdir(parents=True)
    (vendor / "models.toml").write_text('''
[providers.deepseek]
protocol = "openai"
base_url = "https://api.deepseek.com"
credential = { file = ".env", env = "DEEPSEEK_API_KEY" }

[models.deepseek-flash]
provider = "deepseek"
model = "deepseek-flash"
''', encoding="utf-8")
    (vendor / ".env").write_text("DEEPSEEK_API_KEY=offline-deepseek-key\n", encoding="utf-8")

    def create(settings):
        observed.append(settings)
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setitem(PROVIDERS, "openai", replace(PROVIDERS["openai"], create_client=create))
    assert interact(["/model", "3", "y", "/model use openai-luna", "y", "/quit"]) == 0
    _, deepseek, openai_settings = observed
    assert (deepseek.model, deepseek.api_key, deepseek.proxy_url) == ("deepseek-flash", "offline-deepseek-key", None)
    assert (openai_settings.api_key, openai_settings.proxy_url) == ("offline-openai-key", "http://127.0.0.1:7890")
    output = capsys.readouterr().out
    assert "DeepSeek\n  3 | deepseek-flash | deepseek-flash | 直连" in output
    assert "切换预览 | openai-luna | openai | gpt-6-luna | 代理" in output
    assert "offline-deepseek-key" not in output and "127.0.0.1:7890" not in output


def test_number_refers_to_displayed_alias_even_if_groups_are_reordered(switch_cli):
    interact, _, catalog, observed, requests = switch_cli
    catalog.write_text(GROUPED_CATALOG, encoding="utf-8")

    def commands():
        yield "/model"
        head, first, remainder = GROUPED_CATALOG.partition("[models.openai-sol-62]")
        first_entry, second, after = remainder.partition("[models.openai-astra-62]")
        second_entry, third, last = after.partition("[models.openai-terra-61]")
        catalog.write_text(head + second + second_entry + first + first_entry + third + last, encoding="utf-8")
        yield "2"
        yield "y"
        yield "/quit"

    assert interact(commands()) == 0
    assert observed[-1].model == "gpt-6.2-astra"
    assert not requests


def test_grouped_menu_rejects_identity_changes_at_confirmation(switch_cli, capsys):
    interact, home, catalog, observed, requests = switch_cli
    catalog.write_text(GROUPED_CATALOG, encoding="utf-8")

    def commands():
        yield "/model"
        yield "2"
        catalog.write_text(GROUPED_CATALOG.replace("gpt-6.2-astra", "gpt-6.2-sol"), encoding="utf-8")
        yield "y"
        yield "/quit"

    assert interact(commands()) == 0
    output = capsys.readouterr().out
    assert "切换预览 | openai-astra-62" in output
    assert "模型清单在选择期间已更新" in output
    assert len(observed) == 1 and not requests and not home.entries()


def test_interrupt_after_atomic_publish_keeps_the_published_successor(switch_cli, monkeypatch, capsys):
    from python_agent.mechanisms.conversations import _Conversation

    interact, home, _, _, _ = switch_cli
    publish = _Conversation.publish_meta

    def interrupt_after_publish(conversation, meta):
        publish(conversation, meta)
        raise KeyboardInterrupt

    monkeypatch.setattr(_Conversation, "publish_meta", interrupt_after_publish)
    assert interact(["/model use openai-luna", "y", "/quit"]) == 0
    workspace, = home.entries()
    newest = ConversationStore(home).latest(workspace.id)
    output = capsys.readouterr().out
    assert newest.id in output
    assert "已取消模型切换" not in output


def test_interrupt_between_publication_and_handoff_still_enters_successor(switch_cli, monkeypatch, capsys):
    from python_agent.mechanisms.conversations import _StagedConversationWriter

    interact, home, _, _, _ = switch_cli
    publish = _StagedConversationWriter.publish

    def interrupt_after_return(writer):
        publish(writer)
        raise KeyboardInterrupt

    monkeypatch.setattr(_StagedConversationWriter, "publish", interrupt_after_return)
    assert interact(["/model use openai-luna", "y", "/quit"]) == 0
    workspace, = home.entries()
    newest = ConversationStore(home).latest(workspace.id)
    assert newest.id in capsys.readouterr().out


def test_old_session_cleanup_error_does_not_abort_the_published_successor(switch_cli, monkeypatch, capsys):
    from python_agent.session import AgentSession

    interact, _, _, _, requests = switch_cli
    original_close = AgentSession.close

    def close_first_session(session):
        original_close(session)
        if session.conversation is None:
            raise OSError("private old client details")

    monkeypatch.setattr(AgentSession, "close", close_first_session)
    assert interact(["/model use openai-luna", "y", "new model request", "/quit"]) == 0
    assert len(requests) == 1
    error = capsys.readouterr().err
    assert "继续进入已保存的新会话" in error
    assert "private old client details" not in error


def test_context_rebuild_keeps_active_alias_and_a_model_switch_uses_live_context(switch_cli, monkeypatch, capsys):
    interact, home, catalog, observed, requests = switch_cli
    workspace = home.root.parent
    storage = WorkspaceStorage(home, workspace)
    memory = MemoryStore(workspace / ".memory", storage=storage)
    record, _ = memory.create(MemoryDraft("private decision", "project", "decision summary", "decision body"),
                              via="manual")
    assert interact([f"/context memory exclude {record.id}", "/context set stale note", "/context rebuild --keep none",
                     "y", "/context set live note", "/model use openai-luna", "y", "y", "/quit"],
                    "--sessions", "new") == 0
    output = capsys.readouterr().out
    switch_preview = output.split("切换预览", 1)[1]
    assert "live note" in switch_preview and "stale note" not in switch_preview
    assert f"记忆排除 | {record.id}" in switch_preview and not requests

    [entry] = home.entries()
    store = ConversationStore(home)
    opened = store.latest(entry.id)
    assert opened.profile_name == "openai-luna" and opened.memory_enabled is False

    def change_catalog(_):
        catalog.write_text(CATALOG.replace("gpt-6-luna", "gpt-6-sol"), encoding="utf-8")
        return "y"

    commands = iter(("/context rebuild --keep none", change_catalog, "first rebuilt request", "/quit"))

    def read(prompt):
        choice = next(commands)
        return choice(prompt) if callable(choice) else choice

    monkeypatch.setattr("builtins.input", read)
    assert main(["--workspace", str(workspace), "--agent-home", str(home.root), "--env-file",
                 str(workspace / "test.env"), "--trace", "off", "--sessions", "open", opened.id]) == 0
    rebuilt = store.latest(entry.id)
    assert rebuilt.id != opened.id and rebuilt.profile_name == opened.profile_name and rebuilt.identity == opened.identity
    assert rebuilt.memory_enabled is False
    assert [item.model for item in observed] == ["mimo-v2.6-flash", "mimo-v2.6-flash", "gpt-6-luna",
                                                 "gpt-6-luna", "gpt-6-luna"]
    assert not observed[-1].enable_memory
    [request] = requests
    assert "live note" in request["instructions"] and "Memory catalog:" not in request["instructions"]
    assert store.resume(entry.id, rebuilt.id).context_settings.excluded_memory_ids == (record.id,)
