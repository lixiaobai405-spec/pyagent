from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import pytest

from python_agent.core.models import ModelResponse
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.memory import MemoryConsolidator, MemoryStore
from python_agent.mechanisms.memory import _transaction
from python_agent.mechanisms.memory.models import MemoryConflictError, MemoryDraft


FRONTEND = MemoryDraft("测试命令", "project", "本地测试", "执行 npm test")
BACKEND = MemoryDraft("测试命令", "project", "本地测试", "执行 pytest")


def test_same_title_can_have_distinct_stable_ids(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    first, created = store.create(FRONTEND, via="manual")
    second, _ = store.create(BACKEND, via="auto")
    duplicate, created_again = store.create(FRONTEND, via="auto")
    assert created and not created_again
    assert first.id != second.id and duplicate == first
    assert first.filename == f"{first.id}.md"
    assert first.revision == hashlib.sha256((store.root / first.filename).read_bytes()).hexdigest()
    assert (first.created_via, second.created_via) == ("manual", "auto")


def test_exact_comparison_preserves_case_and_markdown_indentation(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    for body in ("    Export", "Export", "    export", "    Export\n", "    Export\r"):
        draft = MemoryDraft("name", "project", "description", body)
        assert MemoryDraft.from_document(draft.to_document()) == draft
        saved, created = store.create(draft, via="manual")
        assert created and saved.body == body
        assert store.get(saved.id).draft == draft
        assert store.create(draft, via="auto") == (saved, False)
    windows = MemoryDraft("name", "project", "description", "    Export\r\n")
    assert MemoryDraft.from_document(windows.to_document()) == windows
    existing, created = store.create(windows, via="manual")
    assert not created and existing.body == "    Export\n"


def test_legacy_read_and_upgrade_preserve_file_and_original_markdown(tmp_path):
    root = tmp_path / "memory"
    root.mkdir()
    old_path = root / "original.md"
    body = b"\r\n    Use Make\r\n\r\nKeep the trailing space. \r\n"
    original = b"---\r\nname: Build\r\ntype: project\r\ndescription: Command\r\nextra: yes # keep me\r\n---\r\n" + body
    old_path.write_bytes(original)
    store = MemoryStore(root)

    legacy, = store.snapshot()
    assert legacy.id is None and legacy.status == "active"
    assert store.read_memory_file(old_path.name) is not None
    assert old_path.read_bytes() == original and list(root.iterdir()) == [old_path]

    upgraded, = store.upgrade_legacy({legacy.filename: legacy.revision})
    assert upgraded.filename == old_path.name and upgraded.id.startswith("mem_")
    assert upgraded.created_via == upgraded.updated_via == "legacy"
    assert upgraded.body == legacy.body
    assert b"extra: yes # keep me\r\n" in old_path.read_bytes()
    assert old_path.read_bytes().endswith(b"---\r\n" + body)
    assert store.upgrade_legacy({legacy.filename: legacy.revision}) == ()
    assert store.get(upgraded.id) == upgraded


def test_management_uses_revisions_and_rebuilds_active_index(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    saved, _ = store.create(FRONTEND, via="manual")
    disabled = store.set_status(saved.id, "disabled", expected_revision=saved.revision)
    assert disabled.id == saved.id and disabled.revision != saved.revision
    assert disabled.filename not in store.read_memory_index()
    assert store.create(FRONTEND, via="auto") == (disabled, False)
    with pytest.raises(MemoryConflictError):
        store.update(saved.id, BACKEND, expected_revision=saved.revision, via="auto")

    edited = store.update(saved.id, BACKEND, expected_revision=disabled.revision, via="auto")
    assert (edited.id, edited.status, edited.created_via, edited.updated_via) == (saved.id, "disabled", "manual", "auto")
    restored = store.set_status(saved.id, "active", expected_revision=edited.revision)
    assert restored.updated_via == "manual" and restored.filename in store.read_memory_index()
    with pytest.raises(MemoryConflictError):
        store.delete(saved.id, expected_revision=edited.revision)
    store.delete(saved.id, expected_revision=restored.revision)
    assert store.read_memory_file(saved.filename) is None
    assert store.get(saved.id) is None and store.read_memory_index() == ""
    assert {path.name for path in store.root.iterdir()} == {".lock", "MEMORY.md"}


def test_stale_legacy_upgrade_preserves_every_original(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    old = store.write_memory_file("Old", "project", "Old command", "Use Make")
    store.write_memory_file("Other", "project", "Other command", "Use Task")
    expected = {record.filename: record.revision for record in store.snapshot()}
    old.write_bytes(old.read_bytes() + b"\n")
    with pytest.raises(MemoryConflictError):
        store.upgrade_legacy(expected)
    assert all(record.id is None for record in store.snapshot())


def test_upgrading_plain_windows_markdown_preserves_visible_body(tmp_path):
    store = MemoryStore(tmp_path)
    path = tmp_path / "old.md"
    original = b"# Old\r\n\r\nUse Task\r\n"
    path.write_bytes(original)
    record, = store.snapshot()
    upgraded, = store.upgrade_legacy({record.filename: record.revision})

    assert path.read_bytes().endswith(original)
    assert upgraded.body == record.body


def test_line_endings_do_not_duplicate_an_existing_record(tmp_path):
    store = MemoryStore(tmp_path)
    path = tmp_path / "old.md"
    draft = MemoryDraft("Old", "project", "Test command", "Use Task\n\n    options")
    original = draft.to_document().replace("\n", "\r\n").encode("utf-8")
    path.write_bytes(original)

    existing, created = store.create(draft, via="manual")
    assert not created
    assert existing.filename == "old.md" and path.read_bytes() == original


def test_auto_extraction_deduplicates_markdown_with_indentation(tmp_path):
    store = MemoryStore(tmp_path)
    draft = MemoryDraft("Old", "project", "Test command", "    Run Task\n    options")
    existing, _ = store.create(draft, via="manual")
    operation = {**draft.metadata(), "scope": "persistent", "op": "create", "body": draft.body}
    response = ModelResponse([{"type": "text", "text": json.dumps([operation])}])
    model = SimpleNamespace(complete=lambda **kwargs: response)

    assert MemoryConsolidator(store, model).extract([{"role": "user", "content": "记住测试命令"}]) == 0
    assert store.snapshot() == (existing,)


def test_old_filename_writes_cannot_overwrite_or_replace_managed_records(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    path = store.write_memory_file("Old", "project", "Old command", "Use Make")
    legacy, = store.snapshot()
    upgraded, = store.upgrade_legacy({path.name: legacy.revision})
    with pytest.raises(MemoryConflictError):
        store.write_memory_file("Old", "project", "Updated command", "Use Task")
    assert not store.replace_memory_files(store.list_memory_files(), [])
    assert store.get(upgraded.id) == upgraded


def test_old_writes_preserve_disabled_legacy_records(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    store.write_memory_file("Active", "project", "Current command", "Use Make")
    disabled = store.root / "old.md"
    original = b"---\nname: Old\ntype: project\nstatus: disabled\n---\n\nUse Task\n"
    disabled.write_bytes(original)

    with pytest.raises(MemoryConflictError):
        store.write_memory_file("Old", "project", "Replacement", "Use Python")
    assert not store.replace_memory_files(store.list_memory_files(), [])
    assert disabled.read_bytes() == original


def test_workspaces_have_independent_memory_and_empty_reads_do_not_register(tmp_path):
    home = AgentHome(tmp_path / "agent-home")
    front = MemoryStore(tmp_path / "front" / ".memory", storage=WorkspaceStorage(home, tmp_path / "front"))
    back = MemoryStore(tmp_path / "back" / ".memory", storage=WorkspaceStorage(home, tmp_path / "back"))
    assert front.snapshot() == () and back.read_memory_index() == ""
    assert not home.root.exists()
    saved, _ = front.create(FRONTEND, via="manual")
    assert back.get(saved.id) is None and len(home.entries()) == 1


def test_concurrent_processes_deduplicate_same_draft(tmp_path):
    memory = tmp_path / "memory"
    gate = tmp_path / "go"
    worker = """
from pathlib import Path
import sys
import time
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft

memory, gate = map(Path, sys.argv[1:])
while not gate.exists():
    time.sleep(0.01)
store = MemoryStore(memory)
record, created = store.create(MemoryDraft('Build', 'project', 'Local', 'Use Make'), via='manual')
print(record.id, created)
"""
    args = [sys.executable, "-c", worker, str(memory), str(gate)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as second:
            gate.touch()
            results = [process.communicate(timeout=20) for process in (first, second)]
            assert first.returncode == second.returncode == 0, results
    saved, = MemoryStore(memory).snapshot()
    assert {out.strip() for out, _ in results} == {f"{saved.id} True", f"{saved.id} False"}


def test_merge_rechecks_sources_and_records_direct_ids(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    first, _ = store.create(FRONTEND, via="manual")
    second, _ = store.create(BACKEND, via="auto")
    keep, _ = store.create(MemoryDraft("Keep", "project", "Unrelated", "Other content"), via="manual")
    draft = MemoryDraft("Run tests", "project", "Test all", "Use npm test and pytest")
    sources = {first.id: first.revision, second.id: second.revision}

    with pytest.raises(MemoryConflictError):
        store.merge(keep.draft, expected_revisions=sources)
    with pytest.raises(MemoryConflictError):
        store.merge(draft, expected_revisions={first.id: first.revision, "mem_" + "0" * 32: second.revision})
    with pytest.raises(ValueError):
        store.merge(draft, expected_revisions={first.id: first.revision})
    disabled = store.set_status(second.id, "disabled", expected_revision=second.revision)
    with pytest.raises(MemoryConflictError):
        store.merge(draft, expected_revisions={first.id: first.revision, second.id: disabled.revision})
    restored = store.set_status(second.id, "active", expected_revision=disabled.revision)
    changed = store.update(second.id, MemoryDraft("Run tests", "project", "Backend", "Use pytest -q"),
                           expected_revision=restored.revision, via="manual")
    with pytest.raises(MemoryConflictError):
        store.merge(draft, expected_revisions=sources)

    merged = store.merge(draft, expected_revisions={first.id: first.revision, second.id: changed.revision})
    assert merged.merged_from == (first.id, second.id)
    assert merged.id not in sources and merged.created_via == "auto"
    assert store.find_merge_result(first.id) == store.find_merge_result(second.id) == merged
    assert store.get(first.id) is store.get(second.id) is None
    assert store.get(keep.id) == keep


def test_unlocked_legacy_snapshot_retries_when_writer_creates_lock(tmp_path, monkeypatch):
    root = tmp_path / "memory"
    root.mkdir()
    old_path = root / "old.md"
    old_path.write_text(FRONTEND.to_document(), encoding="utf-8")
    store = MemoryStore(root)
    read_started, release = Event(), Event()
    original = _transaction.read_bytes

    def hold_first_legacy_read(path):
        result = original(path)
        if path == old_path and not read_started.is_set():
            read_started.set()
            assert release.wait(timeout=5)
        return result

    monkeypatch.setattr(_transaction, "read_bytes", hold_first_legacy_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        reader = pool.submit(store.snapshot)
        try:
            assert read_started.wait(timeout=5) and not (root / ".lock").exists()
            added, _ = MemoryStore(root).create(BACKEND, via="manual")
        finally:
            release.set()
        assert added in reader.result(timeout=5)


class InterruptedWrite(BaseException):
    pass


@pytest.mark.parametrize("interrupt_at", ["record-published", "index-unpublished", "commit-published"])
def test_interruption_reads_last_committed_version_then_recovers(tmp_path, monkeypatch, interrupt_at):
    root = tmp_path / "memory"
    store = MemoryStore(root)
    saved, _ = store.create(FRONTEND, via="manual")
    revised = MemoryDraft("Backend tools", "project", "Runner", "Use pytest -q")
    original_index = store.read_memory_index()
    original_replace = os.replace

    def interrupt(source, destination):
        target = Path(destination).name
        if interrupt_at == "index-unpublished" and target == "MEMORY.md":
            raise InterruptedWrite
        marker = target == ".memory-journal.json" and json.loads(Path(source).read_bytes())["state"] == "committed"
        original_replace(source, destination)
        if (interrupt_at == "record-published" and target == saved.filename
                or interrupt_at == "commit-published" and marker):
            raise InterruptedWrite

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        with pytest.raises(InterruptedWrite):
            store.update(saved.id, revised, expected_revision=saved.revision, via="manual")

    assert revised.body in (root / saved.filename).read_text(encoding="utf-8")
    reader = MemoryStore(root)
    snapshot, = reader.snapshot()
    if interrupt_at == "commit-published":
        assert snapshot.draft == revised and snapshot.revision != saved.revision
        assert revised.description in reader.read_memory_index()
        assert revised.body in reader.read_memory_file(saved.filename)
    else:
        assert snapshot == saved and reader.read_memory_index() == original_index
        assert saved.body in reader.read_memory_file(saved.filename)
    assert (root / ".memory-journal.json").is_file()

    other, _ = reader.create(BACKEND, via="manual")
    assert reader.get(saved.id) == snapshot and reader.get(other.id) == other
    assert hashlib.sha256((root / saved.filename).read_bytes()).hexdigest() == snapshot.revision
    assert not (root / ".memory-stage").exists() and not (root / ".memory-journal.json").exists()


def test_index_write_failure_rolls_back_record_and_catalog_immediately(tmp_path, monkeypatch):
    store = MemoryStore(tmp_path / "memory")
    saved, _ = store.create(FRONTEND, via="manual")
    before = {path.name: path.read_bytes() for path in store.root.iterdir()}
    original = os.replace
    def fail_index(source, destination):
        if Path(destination).name == "MEMORY.md":
            raise OSError("simulated index write error")
        original(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_index)
        with pytest.raises(OSError, match="simulated index"):
            store.delete(saved.id, expected_revision=saved.revision)
    assert {path.name: path.read_bytes() for path in store.root.iterdir()} == before
