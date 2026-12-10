from concurrent.futures import Future, ThreadPoolExecutor
import json
import subprocess
import sys
import threading

import pytest

from python_agent.infrastructure import agent_home
from python_agent.infrastructure.agent_home import AgentHome, StorageError
from python_agent.mechanisms import conversations as conversation_module
from python_agent.mechanisms.context.rebuild import ContextSettings, ImportedQA, RebuildBaseline
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity


IDENTITY = ModelIdentity("anthropic", "https://example.test", "offline")
MEMORY_ID = "mem_" + "e" * 32


@pytest.fixture
def conversations(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = AgentHome(tmp_path / "user-data")
    return ConversationStore(home), home.register(workspace)


def save(writer, letter, question):
    writer.save_turn(turn_id=letter * 32, question=question, answer=f"回复 {letter}",
                     messages=[{"role": "user", "content": question}])


def test_metadata_and_committed_messages_can_be_read_again(conversations):
    store, entry = conversations
    empty = store.create(entry.id, "重复名称", IDENTITY)
    first = store.create(entry.id, "重复名称", IDENTITY)
    assert empty.id != first.id
    assert store.latest(entry.id) is None
    assert store.resume(entry.id, empty.id).messages == []
    assert store.history(entry.id, empty.id) == []
    with store.writer(entry.id, first.id) as writer:
        save(writer, "a", "  第一轮\n附注  ")
        save(writer, "a", "Retry does not duplicate the committed turn")
        assert store.rename(entry.id, first.id, "  改名  ").name == "改名"
        save(writer, "b", "第二轮")

    reopened = ConversationStore(AgentHome(store.home.root))
    located_entry, latest = reopened.locate(first.id)
    assert located_entry == entry
    assert latest == reopened.latest(entry.id)
    assert latest.name == "改名" and latest.identity == IDENTITY
    assert reopened.resume(entry.id, first.id).messages == [{"role": "user", "content": "第二轮"}]
    history_path = store.home.directory(entry) / "sessions" / first.id / "history.jsonl"
    assert latest.history_bytes == history_path.stat().st_size
    rows = reopened.history(entry.id, first.id)
    assert [(row["question"], row["answer"]) for row in rows] == [
        ("  第一轮\n附注  ", "回复 a"), ("第二轮", "回复 b"),
    ]
    assert rows[-1]["time"] == latest.updated_at
    assert rows == [json.loads(line) for line in history_path.read_text(encoding="utf-8").splitlines()]
    with pytest.raises(StorageError, match="写锁已释放"):
        save(writer, "c", "closed")
    with pytest.raises(StorageError, match="会话 ID"):
        reopened.locate("../outside")
    with pytest.raises(StorageError, match="会话名称"):
        store.create(entry.id, "\n", IDENTITY)


@pytest.mark.parametrize("initial", [False, True])
@pytest.mark.parametrize("failure_stage", ["partial_history", "publish_meta"])
def test_interrupted_commit_preserves_the_previous_snapshot_and_retries(
        conversations, monkeypatch, initial, failure_stage):
    store, entry = conversations
    first = store.create(entry.id, None, IDENTITY)
    with store.writer(entry.id, first.id) as writer:
        if initial:
            save(writer, "a", "原提交")
        before = writer.resume()
        before_rows = store.history(entry.id, first.id)
        with monkeypatch.context() as fault:
            if failure_stage == "partial_history":
                def fail(offset, _row):
                    path = store.home.directory(entry) / "sessions" / first.id / "history.jsonl"
                    with path.open("a+b") as handle:
                        handle.truncate(offset)
                        handle.write(b'{"question": "incomplete')
                    raise OSError("injected partial append")

                fault.setattr(writer._conversation, "append_history", fail)
            else:
                def fail(_meta):
                    raise OSError("injected replace failure")

                fault.setattr(writer, "publish_meta", fail)
            with pytest.raises(OSError, match="injected"):
                save(writer, "b", "未提交")

    restarted = ConversationStore(AgentHome(store.home.root))
    assert restarted.resume(entry.id, first.id) == before
    assert restarted.history(entry.id, first.id) == before_rows
    with restarted.writer(entry.id, first.id) as writer:
        save(writer, "c", "重试后的轮次")
    assert [row["question"] for row in restarted.history(entry.id, first.id)] == [
        *[row["question"] for row in before_rows], "重试后的轮次",
    ]
    assert restarted.resume(entry.id, first.id).messages[-1]["content"] == "重试后的轮次"


def test_process_can_read_open_conversation_and_write_another(conversations):
    store, entry = conversations
    first = store.create(entry.id, None, IDENTITY)
    second = store.create(entry.id, None, IDENTITY)
    child = """
import sys
from pathlib import Path
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.mechanisms.conversations import ConversationBusy, ConversationStore

root, workspace, first, second = sys.argv[1:]
store = ConversationStore(AgentHome(Path(root)))
assert len(store.sessions(workspace)) == 2
assert store.history(workspace, first)[0]["question"] == "saved"
try:
    with store.writer(workspace, first):
        raise AssertionError("second writer should not enter")
except ConversationBusy:
    pass
with store.writer(workspace, second) as writer:
    writer.save_turn(turn_id="d" * 32, question="different session", answer="okay", messages=[])
"""
    with store.writer(entry.id, first.id) as writer:
        save(writer, "a", "saved")
        result = subprocess.run([sys.executable, "-c", child, str(store.home.root), entry.id, first.id, second.id],
                                text=True, capture_output=True, timeout=15)
        assert result.returncode == 0, result.stderr
        assert store.history(entry.id, second.id)[0]["question"] == "different session"


def test_history_second_commit_does_not_extend_in_progress_read(conversations, monkeypatch):
    store, entry = conversations
    first = store.create(entry.id, None, IDENTITY)
    decoding = threading.Event()
    commit_done = threading.Event()
    original_loads = json.loads

    def pause_on_history(data):
        if isinstance(data, bytes):
            decoding.set()
            assert commit_done.wait(5)
        return original_loads(data)

    monkeypatch.setattr(json, "loads", pause_on_history)
    with store.writer(entry.id, first.id) as writer, ThreadPoolExecutor(max_workers=1) as pool:
        save(writer, "a", "opened prefix")
        history = pool.submit(store.history, entry.id, first.id)
        try:
            assert decoding.wait(5)
            save(writer, "b", "new turn")
        finally:
            commit_done.set()
        assert [row["question"] for row in history.result(timeout=5)] == ["opened prefix"]
    assert [row["question"] for row in store.history(entry.id, first.id)] == ["opened prefix", "new turn"]


def test_abrupt_process_exit_at_commit_keeps_last_saved_turn(conversations):
    store, entry = conversations
    first = store.create(entry.id, None, IDENTITY)
    with store.writer(entry.id, first.id) as writer:
        save(writer, "a", "saved")
    child = """
import os
import sys
from pathlib import Path
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.mechanisms.conversations import ConversationStore

root, workspace, session = sys.argv[1:]
store = ConversationStore(AgentHome(Path(root)))
with store.writer(workspace, session) as writer:
    writer.publish_meta = lambda meta: os._exit(37)
    writer.save_turn(turn_id="b" * 32, question="crashed", answer="lost", messages=[])
"""
    result = subprocess.run([sys.executable, "-c", child, str(store.home.root), entry.id, first.id],
                            text=True, capture_output=True, timeout=15)
    assert result.returncode == 37, result.stderr
    assert store.history(entry.id, first.id)[0]["question"] == "saved"
    assert store.resume(entry.id, first.id).messages[-1]["content"] == "saved"
    with store.writer(entry.id, first.id) as writer:
        save(writer, "c", "recovered")
    assert [row["question"] for row in store.history(entry.id, first.id)] == ["saved", "recovered"]


def test_existing_v1_metadata_defaults_to_no_rebuild_and_remains_writable(conversations):
    store, entry = conversations
    first = store.create(entry.id, None, IDENTITY)
    path = store.home.directory(entry) / "sessions" / first.id / "meta.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    for field in ("profile_name", "baseline_at", "memory_enabled"):
        del payload[field]
    payload["schema_version"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")

    snapshot = store.resume(entry.id, first.id)
    assert snapshot.meta == first
    assert snapshot.context_settings == ContextSettings()
    assert store.baseline(entry.id, first.id) is None
    with store.writer(entry.id, first.id) as writer:
        save(writer, "a", "v1 still works")
    assert store.latest(entry.id).id == first.id
    assert store.history(entry.id, first.id)[0]["question"] == "v1 still works"
    named = store.create(entry.id, None, IDENTITY, profile_name="mimo")
    assert store.locate(named.id)[1].profile_name == "mimo"


def test_context_settings_are_saved_and_cleared_without_rewriting_a_turn(conversations):
    store, entry = conversations
    original = store.create(entry.id, None, IDENTITY)
    other = store.create(entry.id, None, IDENTITY)
    folder = store.home.directory(entry) / "sessions" / original.id
    settings = ContextSettings("第一行\n第二行", (MEMORY_ID,))

    with store.writer(entry.id, original.id) as writer:
        save(writer, "a", "已保存的问答")
        before = {name: (folder / name).read_bytes() for name in ("meta.json", "history.jsonl", "context.json")}
        writer.save_context_settings(settings)
        assert writer.resume().context_settings == settings
        assert all((folder / name).read_bytes() == saved for name, saved in before.items())

    reopened = ConversationStore(AgentHome(store.home.root))
    assert reopened.resume(entry.id, original.id).context_settings == settings
    assert reopened.resume(entry.id, other.id).context_settings == ContextSettings()
    with reopened.writer(entry.id, original.id) as active_writer:
        with pytest.raises(StorageError, match="写锁已释放"):
            writer.save_context_settings(ContextSettings("失效写入"))
        assert active_writer.resume().context_settings == settings
        active_writer.save_context_settings(ContextSettings())

    resumed = reopened.resume(entry.id, original.id)
    assert resumed.context_settings == ContextSettings()
    assert resumed.messages == [{"role": "user", "content": "已保存的问答"}]
    assert all((folder / name).read_bytes() == saved for name, saved in before.items())


def test_context_settings_replace_failure_preserves_previous_settings(conversations, monkeypatch):
    store, entry = conversations
    original = store.create(entry.id, None, IDENTITY)
    folder = store.home.directory(entry) / "sessions" / original.id
    settings_path = folder / "context.settings.json"
    settings = ContextSettings("上一次成功保存的说明", (MEMORY_ID,))
    replace = agent_home.os.replace

    def reject_settings_replace(source, destination):
        if destination == settings_path:
            raise OSError("injected settings replace failure")
        return replace(source, destination)

    with store.writer(entry.id, original.id) as writer:
        writer.save_context_settings(settings)
        before = writer.resume()
        files_before = {path.name for path in folder.iterdir()}
        settings_before = settings_path.read_bytes()
        with monkeypatch.context() as fault:
            fault.setattr(agent_home.os, "replace", reject_settings_replace)
            with pytest.raises(StorageError, match="无法保存会话上下文设置"):
                writer.save_context_settings(ContextSettings())
        assert writer.resume() == before
        assert {path.name for path in folder.iterdir()} == files_before
        assert settings_path.read_bytes() == settings_before
        writer.save_context_settings(ContextSettings())

    assert store.resume(entry.id, original.id).context_settings == ContextSettings()


@pytest.mark.parametrize("operation", ["settings", "turn", "publish"])
def test_writer_exit_holds_lease_until_storage_operation_finishes(conversations, monkeypatch, operation):
    store, entry = conversations
    if operation == "publish":
        lease = store.stage_rebuild(entry.id, IDENTITY, None, RebuildBaseline((), None, None))
    else:
        initial = store.create(entry.id, None, IDENTITY)
        lease = store.writer(entry.id, initial.id)

    ready = Future()
    replacing = threading.Event()
    finish_replace = threading.Event()
    close = threading.Event()
    closing = threading.Event()
    released = threading.Event()

    def keep_lease():
        with lease as writer:
            ready.set_result(writer)
            assert close.wait(5)
            closing.set()
        released.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        lease_task = pool.submit(keep_lease)
        try:
            writer = ready.result(timeout=5)
            session_id = writer.resume().meta.id
            replace = agent_home.os.replace
            filename = "context.settings.json" if operation == "settings" else "meta.json"

            def pause_after_replace(source, destination):
                replace(source, destination)
                if destination.name == filename and destination.parent.name == session_id:
                    replacing.set()
                    assert finish_replace.wait(5)

            monkeypatch.setattr(agent_home.os, "replace", pause_after_replace)
            if operation == "settings":
                write_task = pool.submit(writer.save_context_settings, ContextSettings("保留写锁"))
            elif operation == "turn":
                write_task = pool.submit(save, writer, "a", "保存轮次")
            else:
                write_task = pool.submit(writer.publish)

            assert replacing.wait(5)
            close.set()
            assert closing.wait(5)
            assert not released.wait(0.2)
            with pytest.raises(conversation_module.ConversationBusy):
                with store.writer(entry.id, session_id):
                    pytest.fail("the writing lease was released before storage finished")
        finally:
            finish_replace.set()
            close.set()
        write_task.result(timeout=5)
        lease_task.result(timeout=5)

    with store.writer(entry.id, session_id) as reopened:
        assert reopened.resume().meta.id == session_id


def test_legacy_baseline_fallback_and_explicit_clear(conversations):
    store, entry = conversations
    legacy_note = "旧版重建起点包含的说明"
    with store.stage_rebuild(entry.id, IDENTITY, None, RebuildBaseline((), legacy_note, None)) as stage:
        session_id = stage.publish().id
    folder = store.home.directory(entry) / "sessions" / session_id
    path = folder / "baseline.json"
    legacy_data = {"schema_version": 1, "entries": [], "note": legacy_note, "memory_enabled": None}
    path.write_text(json.dumps(legacy_data), encoding="utf-8")
    expected = path.read_bytes()

    with store.writer(entry.id, session_id) as writer:
        assert writer.resume().context_settings == ContextSettings(legacy_note)
        writer.save_context_settings(ContextSettings())
    snapshot = store.resume(entry.id, session_id)
    assert snapshot.context_settings == ContextSettings()
    assert snapshot.baseline.note == legacy_note
    assert path.read_bytes() == expected


def test_rebuild_keeps_its_own_history_and_resumes_latest_committed_messages(conversations):
    store, entry = conversations
    source = store.create(entry.id, None, IDENTITY)
    with store.writer(entry.id, source.id) as writer:
        save(writer, "a", "保留的问题")
        save(writer, "b", "留在来源会话的问题")
        source_snapshot = writer.resume()

    entry_from_source = ImportedQA("保留的问题", "回复 a", source.id, "a" * 32, 1)
    entries = [entry_from_source, ImportedQA(" 临时问题 \n", " 临时答复\n ", source_number=3)]
    initial_settings = ContextSettings("本轮请用新端口。", (MEMORY_ID,))
    baseline = RebuildBaseline(entries, initial_settings.note, False, initial_settings.excluded_memory_ids)
    entries.clear()
    expected = [
        {"role": "user", "content": "保留的问题"},
        {"role": "assistant", "content": "回复 a"},
        {"role": "user", "content": " 临时问题 \n"},
        {"role": "assistant", "content": " 临时答复\n "},
    ]

    with store.stage_rebuild(entry.id, IDENTITY, "new-model", baseline) as stage:
        staged = stage.resume()
        assert staged.messages == expected and staged.baseline == baseline
        assert staged.context_settings == initial_settings
        session_id = staged.meta.id
        assert store.latest(entry.id) == source_snapshot.meta
        with pytest.raises(StorageError, match="找不到该会话"):
            store.locate(session_id)
        with pytest.raises(StorageError, match="先发布"):
            save(stage, "c", "不能提前保存")
        with pytest.raises(StorageError, match="先发布"):
            stage.save_context_settings(ContextSettings())

        published = stage.publish()
        assert stage.publish() == published
        assert published.profile_name == "new-model" and published.memory_enabled is False
        assert published.baseline_at and published.updated_at is None and published.last_turn_id is None
        assert not published.history_bytes and not store.history(entry.id, session_id)
        assert store.latest(entry.id) == published
        snapshot = store.resume(entry.id, session_id)
        assert snapshot.messages == expected
        assert snapshot.context_settings == initial_settings
        save(stage, "c", "新会话第一轮")

    reopened = ConversationStore(AgentHome(store.home.root))
    assert reopened.baseline(entry.id, session_id) == baseline
    snapshot = reopened.resume(entry.id, session_id)
    assert snapshot.messages == [{"role": "user", "content": "新会话第一轮"}]
    assert snapshot.context_settings == initial_settings
    with reopened.writer(entry.id, session_id) as writer:
        writer.save_context_settings(ContextSettings())
    assert reopened.resume(entry.id, session_id).context_settings == ContextSettings()
    assert reopened.baseline(entry.id, session_id).excluded_memory_ids == (MEMORY_ID,)
    assert reopened.history(entry.id, session_id)[0]["time"] == reopened.latest(entry.id).updated_at
    assert reopened.resume(entry.id, source.id) == source_snapshot
    assert len(reopened.history(entry.id, source.id)) == 2
    with store.stage_rebuild(entry.id, IDENTITY, "third-model", RebuildBaseline((entry_from_source,), None, None)) as stage:
        second_rebuild = stage.publish()
    assert reopened.baseline(entry.id, second_rebuild.id).entries == (entry_from_source,)


def test_empty_published_rebuild_participates_in_latest_without_a_turn(conversations, monkeypatch):
    store, entry = conversations
    times = iter(f"2026-12-05T09:00:0{second}+00:00" for second in range(6))
    monkeypatch.setattr(conversation_module, "_now", lambda: next(times))
    old = store.create(entry.id, None, IDENTITY)
    with store.stage_rebuild(entry.id, IDENTITY, "mimo", RebuildBaseline((), None, True)) as stage:
        # An existing conversation may commit a turn while the new session is being initialized.
        with store.writer(entry.id, old.id) as writer:
            save(writer, "a", "已有会话提交")
        assert store.latest(entry.id).id == old.id
        empty = stage.publish()
    store.create(entry.id, None, IDENTITY)

    assert store.latest(entry.id) == empty
    assert empty.created_at == "2026-12-05T09:00:01+00:00"
    assert empty.baseline_at == "2026-12-05T09:00:03+00:00"
    assert store.resume(entry.id, empty.id).messages == []
    with store.writer(entry.id, old.id) as writer:
        save(writer, "b", "较新的普通轮次")
    assert store.latest(entry.id).id == old.id


@pytest.mark.parametrize("failure", ["baseline", "constructor", "publish"])
def test_unpublished_rebuild_rolls_back_on_failure(conversations, monkeypatch, failure):
    store, entry = conversations
    source = store.create(entry.id, None, IDENTITY)
    root = store.home.directory(entry) / "sessions"
    if failure == "baseline":
        original = conversation_module._Conversation.publish_baseline

        def fail_baseline(conversation, baseline):
            original(conversation, baseline)
            raise OSError("injected stage failure")

        monkeypatch.setattr(conversation_module._Conversation, "publish_baseline", fail_baseline)

    with pytest.raises((StorageError, RuntimeError), match="重建|constructor"):
        baseline = RebuildBaseline((), "未发布的说明", None, (MEMORY_ID,))
        with store.stage_rebuild(entry.id, IDENTITY, "mimo", baseline) as stage:
            if failure == "constructor":
                raise RuntimeError("constructor failed before publication")

            def fail_publish(_meta):
                raise OSError("injected publish failure")

            monkeypatch.setattr(stage, "publish_meta", fail_publish)
            stage.publish()

    assert [directory.name for directory in root.iterdir()] == [source.id]
    assert store.sessions(entry.id) == [source]
    assert store.latest(entry.id) is None


def test_rebuild_stays_write_leased_after_publication(conversations):
    store, entry = conversations
    child = """
import sys
from pathlib import Path
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.mechanisms.conversations import ConversationBusy, ConversationStore

root, workspace, session = sys.argv[1:]
store = ConversationStore(AgentHome(Path(root)))
assert store.latest(workspace).id == session
assert store.resume(workspace, session).messages == []
try:
    with store.writer(workspace, session):
        raise AssertionError("published session should still have a write lease")
except ConversationBusy:
    pass
"""
    with store.stage_rebuild(entry.id, IDENTITY, "mimo", RebuildBaseline((), None, False)) as stage:
        published = stage.publish()
        result = subprocess.run([sys.executable, "-c", child, str(store.home.root), entry.id, published.id],
                                text=True, capture_output=True, timeout=15)
        assert result.returncode == 0, result.stderr
    with store.writer(entry.id, published.id) as writer:
        save(writer, "a", "released")
