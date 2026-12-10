from pathlib import Path

import pytest

from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.attachment_store import AttachmentStore, attachment_refs
from python_agent.mechanisms.attachments import AttachmentError, load_file_attachment


def test_snapshot_is_immutable_and_survives_reopening(tmp_path):
    source = tmp_path / "source.md"
    source.write_text("snapshot before edit", encoding="utf-8")
    prepared = load_file_attachment(Workspace(tmp_path), source.name)
    directory = tmp_path / "attachments"
    store = AttachmentStore(directory)
    ref = store.write(prepared)
    messages = [{"role": "user", "content": [{"type": "attachment", "ref": ref.to_dict()}]}]
    source.write_text("edit", encoding="utf-8")
    store.close()
    reopened = AttachmentStore(directory)
    assert list(attachment_refs(messages)) == [ref]
    assert reopened.read(ref) == b"snapshot before edit"
    assert reopened.write(prepared) == ref

    path = directory / ref.attachment_id
    path.write_bytes(path.read_bytes()[:-1] + b"?")
    assert not reopened.available(ref)
    with pytest.raises(AttachmentError, match="已损坏"):
        reopened.read(ref)


def test_temporary_storage_is_removed_with_the_session(tmp_path, monkeypatch):
    source = tmp_path / "source.txt"
    source.write_text("one", encoding="utf-8")
    monkeypatch.setenv("TEMP", str(tmp_path))
    store = AttachmentStore()
    item = load_file_attachment(Workspace(tmp_path), source.name)
    try:
        ref = store.write(item)
        assert store.available(ref)
        directory = Path(store._root)
        with store.skip({ref.attachment_id}):
            assert store.is_skipped(ref)
        assert not store.is_skipped(ref)
    finally:
        store.close()
    assert not directory.exists()
    assert source.exists()
