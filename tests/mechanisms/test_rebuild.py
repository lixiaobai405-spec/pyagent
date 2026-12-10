from types import SimpleNamespace

import pytest

from conftest import FakeClient
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.context.rebuild import ContextSettings, ImportedQA, RebuildBaseline
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.session import AgentSession


def test_context_settings_keep_unique_stable_ids_in_order():
    first, second = ("mem_" + letter * 32 for letter in ("e", "f"))
    ids = [second, first, second]
    settings = ContextSettings("  保留说明原文\n", ids)
    baseline = RebuildBaseline((), settings.note, None, ids)
    ids.clear()

    assert settings.note == "  保留说明原文\n"
    assert settings.excluded_memory_ids == (second, first)
    assert baseline.context_settings == settings


@pytest.mark.parametrize("ids", [None, "mem_" + "a" * 32, ("a" * 32,), ("mem_" + "A" * 32,), (17,)])
def test_context_settings_and_baseline_reject_invalid_memory_ids(ids):
    with pytest.raises(ValueError, match="记忆排除 ID"):
        ContextSettings(excluded_memory_ids=ids)
    with pytest.raises(ValueError, match="记忆排除 ID"):
        RebuildBaseline((), None, None, ids)


def test_context_settings_reject_a_non_text_note():
    with pytest.raises(ValueError, match="说明必须是文本"):
        ContextSettings(note=10)


@pytest.mark.parametrize("saved_memory,startup_memory", [(False, True), (True, False)])
def test_rebuild_reaches_new_protocol_as_text_and_preserves_memory_gate(saved_memory, startup_memory,
                                                                         tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    storage = WorkspaceStorage(AgentHome(tmp_path / "data"), project)
    entry = storage.workspace_entry(create=True)
    store = ConversationStore(storage.home)
    identity = ModelIdentity("openai_responses", "https://example.test", "offline")
    settings = Settings(project, protocol=identity.protocol, model=identity.model, enable_memory=startup_memory)
    note = "当前的项目端口是 9002。"
    qa = ImportedQA(" 问题\n原文 ", " 答复原文 ", "a" * 32, "b" * 32, 2)
    baseline = RebuildBaseline((qa,), note, saved_memory)

    def unexpected_memory(*_args):
        pytest.fail("disabled memory must skip catalog, recall, extraction and consolidation")

    def submit(writer, question):
        api = FakeClient([SimpleNamespace(status="completed", output=[{
            "type": "message", "content": [{"type": "output_text", "text": "后续答复"}],
        }])])
        with AgentSession(settings, client=SimpleNamespace(responses=api), storage=storage,
                          managed_writer=writer) as session:
            assert session.baseline == baseline
            assert not session.components.settings.enable_memory
            monkeypatch.setattr(session.components.memory_store, "read_memory_index", unexpected_memory)
            monkeypatch.setattr(session.components.memory_retriever, "load", unexpected_memory)
            monkeypatch.setattr(session.components.memory_consolidator, "extract", unexpected_memory)
            monkeypatch.setattr(session.components.memory_consolidator, "consolidate", unexpected_memory)
            assert session.submit(question).final_text == "后续答复"
        assert len(api.calls) == 1
        request = api.calls[0]
        assert note in request["instructions"]
        assert request["input"][:2] == [
            {"role": "user", "content": qa.question},
            {"role": "assistant", "content": qa.answer},
        ]
        assert request["input"][-1] == {"role": "user", "content": question}
        assert all(set(item) == {"role", "content"} for item in request["input"])

    with store.stage_rebuild(entry.id, identity, "test-model", baseline) as staged:
        session_id = staged.publish().id
        submit(staged, "第一条新问题")
    with store.writer(entry.id, session_id) as writer:
        submit(writer, "续接后的新问题")
    assert settings.enable_memory is startup_memory
    assert [row["question"] for row in store.history(entry.id, session_id)] == ["第一条新问题", "续接后的新问题"]
