import json
from pathlib import Path

import pytest

from python_agent.core.models import ModelResponse
from python_agent.mechanisms.memory import MemoryConsolidator, MemoryRetriever, MemoryStore
from python_agent.mechanisms.memory.models import should_store_memory, validate_memory_record


class FakeModel:
    def __init__(self, text="[]", error=None):
        self.text, self.error = text, error
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.error:
            raise self.error
        return ModelResponse([{"type": "text", "text": self.text}])


def record(name="Use Python", **changes):
    return {"name": name, "description": name + " preference", "body": name + " always", "type": "user", "scope": "persistent", **changes}


def fill_store(store):
    for i in range(10):
        store.write_memory_file(f"Preference {i}", "user", f"Description {i}", f"Body {i}")


def test_store_roundtrip_index_and_independent_instances(tmp_path):
    a, b = MemoryStore(tmp_path / "a"), MemoryStore(tmp_path / "b")
    path = a.write_memory_file("中文 Python", "user", "中文 description", "正文")
    assert path.name == "中文-python.md"
    assert "[中文 Python](中文-python.md)" in a.read_memory_index()
    assert a.list_memory_files()[0]["body"] == "正文"
    assert a.read_memory_file(path.name).startswith("---\n")
    assert b.list_memory_files() == []
    assert b.read_memory_index() == ""


@pytest.mark.parametrize("filename", ["../outside.md", "a/b.md", "a\\b.md", "C:secret", "MEMORY.md", "memory.md"])
def test_store_rejects_paths_and_index(tmp_path, filename):
    store = MemoryStore(tmp_path / "mem")
    with pytest.raises(ValueError):
        store.memory_path(filename)
    assert store.read_memory_file(filename) is None


def test_symlink_boundary(tmp_path):
    store = MemoryStore(tmp_path / "mem")
    store.root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    try:
        (store.root / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    assert store.read_memory_file("linked.md") is None
    assert store.list_memory_files() == []


def test_record_validation_and_deduplication():
    assert should_store_memory(record(), [])
    assert not should_store_memory(record(scope="current_task"), [])
    assert not should_store_memory(record(body="for now only"), [])
    assert not should_store_memory(record(), [record()])
    assert validate_memory_record(record(type="invalid")) is None
    assert validate_memory_record(record(scope="unknown"), require_scope=True) is None


def test_recall_selection_dedup_fallback_and_text_blocks(tmp_path):
    store = MemoryStore(tmp_path)
    store.write_memory_file("Python", "user", "Python preference", "Use Python")
    store.write_memory_file("Other", "project", "Unrelated", "Other body")
    messages = [{"role": "user", "content": [{"type": "text", "text": "Python"}]}]
    model = FakeModel("[1, 1, true, -1, 999]")
    recalled = json.loads(MemoryRetriever(store, model).load(messages))
    # Filename order is other.md, python.md; bool is not a catalog index.
    assert [item["source"] for item in recalled] == ["python.md"]
    fallback = MemoryRetriever(store, FakeModel(error=RuntimeError("offline")))
    assert json.loads(fallback.load(messages))[0]["source"] == "python.md"
    assert fallback.load([]) == ""


def test_extraction_filters_temporary_invalid_and_duplicate_records(tmp_path):
    store = MemoryStore(tmp_path)
    model = FakeModel(json.dumps([record(), record(), record("Temporary", scope="current_task"), {"bad": 1}]))
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.extract([{"role": "user", "content": "Use Python always"}]) == 1
    assert len(store.list_memory_files()) == 1
    assert consolidator.extract([]) == 0
    assert MemoryConsolidator(store, FakeModel(error=RuntimeError("offline"))).extract([{"role": "user", "content": "text"}]) == 0


def test_consolidation_requires_threshold_and_preserves_invalid_result(tmp_path):
    store = MemoryStore(tmp_path)
    assert MemoryConsolidator(store, FakeModel()).consolidate() == 0
    fill_store(store)
    original = {p.name: p.read_bytes() for p in store.root.glob("*.md")}
    assert MemoryConsolidator(store, FakeModel("[]")).consolidate() == 0
    assert original == {p.name: p.read_bytes() for p in store.root.glob("*.md")}


def test_consolidation_commit_and_rollback(tmp_path, monkeypatch):
    store = MemoryStore(tmp_path)
    fill_store(store)
    before = {p.name: p.read_bytes() for p in store.root.glob("*.md")}
    model = FakeModel(json.dumps([record("Merged")]))
    original = Path.write_text
    failed = False

    def fail_once(path, *args, **kwargs):
        nonlocal failed
        if path.name == "merged.md" and not failed:
            failed = True
            raise OSError("simulated write failure")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_once)
        assert MemoryConsolidator(store, model).consolidate() == 0
    assert before == {p.name: p.read_bytes() for p in store.root.glob("*.md")}
    assert MemoryConsolidator(store, model).consolidate() == 1
    assert [r["name"] for r in store.list_memory_files()] == ["Merged"]
