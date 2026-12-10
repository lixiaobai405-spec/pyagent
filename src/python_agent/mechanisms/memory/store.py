# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
from collections.abc import Mapping
from contextlib import contextmanager
import os
from pathlib import Path
from uuid import uuid4

from ...infrastructure.agent_home import checked_path
from ...infrastructure.locking import file_lock
from . import _transaction
from .models import (
    MEMORY_ID,
    MEMORY_STATUSES,
    MEMORY_WRITE_SOURCES,
    MemoryConflictError,
    MemoryDraft,
    MemoryRecord,
    memory_document,
    memory_slug,
    parse_frontmatter,
    read_memory_record,
    render_memory_document,
    set_memory_metadata,
)


INDEX_NAME = "MEMORY.md"


class MemoryStore:
    """A directory of YAML-frontmatter records and a MEMORY.md catalog."""

    def __init__(self, root: Path, *, storage=None):
        self._root, self.storage = Path(root).absolute(), storage
        self.workspace = self._root.parent.resolve()

    @property
    def root(self):
        return self.storage.read_dir("memory") if self.storage else self._root

    @property
    def index(self):
        root = self.root
        return root / INDEX_NAME if root is not None else None

    def memory_path(self, filename: str, allow_index: bool = False) -> Path:
        return self._memory_path(self.root, filename, allow_index)

    def _memory_path(self, root, filename, allow_index=False):
        if (not isinstance(filename, str) or filename in {"", ".", ".."}
                or Path(filename).name != filename or any(char in filename for char in "/\\:\0")):
            raise ValueError(f"Invalid memory filename: {filename}")
        if filename.casefold() == INDEX_NAME.casefold() and not allow_index:
            raise ValueError("The memory index is not a memory record")
        if root is None:
            raise ValueError("Memory directory has not been initialized")
        if not self.storage and not root.resolve().is_relative_to(self.workspace):
            raise ValueError("Memory directory escapes the workspace")
        return checked_path(root / filename)

    def _write_root(self):
        if self.storage:
            return self.storage.write_dir("memory")
        root = checked_path(self._root, directory=True)
        root.mkdir(parents=True, exist_ok=True)
        return root

    @contextmanager
    def _write_lock(self, root):
        with file_lock(checked_path(root / ".lock")):
            _transaction.recover(root)
            yield

    def _read(self, operation, empty):
        root = self.root
        if root is None or not root.is_dir():
            return empty
        lock = checked_path(root / ".lock")
        if not lock.exists():
            # Old stores may have no lock. If a writer appears during this
            # read, discard the unlocked view and retry under its lock.
            try:
                result = operation(root, _transaction.before_images(root))
            except (OSError, ValueError):
                if not lock.exists():
                    raise
            else:
                if not lock.exists():
                    return result
        with file_lock(lock, create=False):
            return operation(root, _transaction.before_images(root))

    def _read_file(self, filename, allow_index=False):
        def read(root, before):
            try:
                path = self._memory_path(root, filename, allow_index)
            except ValueError:
                return None
            key = os.path.normcase(filename)
            for name, document in before.items():
                if os.path.normcase(name) == key:
                    return document
            return _transaction.read_bytes(path)

        raw = self._read(read, None)
        if raw is None:
            return None
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")

    def read_memory_index(self) -> str:
        return (self._read_file(INDEX_NAME, allow_index=True) or "").strip()

    def read_memory_file(self, filename: str) -> str | None:
        return self._read_file(filename)

    def _documents(self, root, before=None) -> dict[str, bytes]:
        before = before or {}
        documents = {}
        for filename in sorted({path.name for path in root.glob("*.md")} | before.keys()):
            try:
                path = self._memory_path(root, filename)
            except ValueError:
                continue
            document = before[filename] if filename in before else _transaction.read_bytes(path)
            if document is not None:
                documents[filename] = document
        return documents

    @staticmethod
    def _records(documents) -> tuple[MemoryRecord, ...]:
        return tuple(read_memory_record(filename, documents[filename]) for filename in sorted(documents))

    def snapshot(self) -> tuple[MemoryRecord, ...]:
        return self._read(lambda root, before: self._records(self._documents(root, before)), ())

    @staticmethod
    def _find(records, memory_id: str) -> MemoryRecord | None:
        if not isinstance(memory_id, str) or not MEMORY_ID.fullmatch(memory_id):
            return None
        matches = [record for record in records if record.id == memory_id]
        if len(matches) > 1:
            raise MemoryConflictError(f"Duplicate memory ID: {memory_id}")
        return matches[0] if matches else None

    def get(self, memory_id: str) -> MemoryRecord | None:
        return self._find(self.snapshot(), memory_id)

    def find_merge_result(self, old_id: str) -> MemoryRecord | None:
        return next((record for record in self.snapshot() if old_id in record.merged_from), None)

    @staticmethod
    def _require_revision(record, target: str, expected: str) -> MemoryRecord:
        if record is None or record.revision != expected:
            raise MemoryConflictError(f"Memory changed or no longer exists: {target}", current=record)
        return record

    @staticmethod
    def _allocate_id(root, occupied) -> str:
        while True:
            memory_id = f"mem_{uuid4().hex}"
            if memory_id not in occupied and not os.path.lexists(root / f"{memory_id}.md"):
                return memory_id

    @staticmethod
    def _check_source(via: str) -> None:
        if via not in MEMORY_WRITE_SOURCES:
            raise ValueError(f"Unknown memory write source: {via}")

    @staticmethod
    def format_catalog(records) -> str:
        lines = []
        for record in records:
            if record.status != "active":
                continue
            name = " ".join(record.name.split())
            first_line = next((line for line in record.body.splitlines() if line.strip()), "")
            description = " ".join((record.description or first_line).split())
            lines.append(f"- [{name}]({record.filename}) - {description}")
        return "\n".join(lines)

    def _commit(self, root, documents, changes):
        future = {name: document for name, document in (documents | changes).items() if document is not None}
        catalog = self.format_catalog(self._records(future))
        index = (catalog + "\n" if catalog else "").encode("utf-8")
        _transaction.commit(root, {**changes, INDEX_NAME: index})

    def _create_record(self, root, records, draft: MemoryDraft, via: str, sources=()):
        memory_id = self._allocate_id(root, {record.id for record in records})
        metadata = {"id": memory_id, "status": "active", "created_via": via, "updated_via": via}
        if sources:
            metadata["merged_from"] = list(sources)
        document = render_memory_document(draft, metadata).encode("utf-8")
        return read_memory_record(f"{memory_id}.md", document), document

    def create(self, draft: MemoryDraft, *, via: str) -> tuple[MemoryRecord, bool]:
        draft.validate()
        self._check_source(via)
        root = self._write_root()
        with self._write_lock(root):
            documents = self._documents(root)
            records = self._records(documents)
            key = draft.content_key
            duplicate = next((record for record in records if record.draft.content_key == key), None)
            if duplicate is not None:
                return duplicate, False
            record, document = self._create_record(root, records, draft, via)
            self._commit(root, documents, {record.filename: document})
            return record, True

    def update(self, memory_id: str, draft: MemoryDraft, *, expected_revision: str, via: str) -> MemoryRecord:
        draft.validate()
        self._check_source(via)
        root = self.root
        if root is None or not root.is_dir():
            return self._require_revision(None, memory_id, expected_revision)
        with self._write_lock(root):
            documents = self._documents(root)
            records = self._records(documents)
            record = self._require_revision(self._find(records, memory_id), memory_id, expected_revision)
            key = draft.content_key
            if record.draft.content_key == key:
                return record
            duplicate = next((other for other in records if other.id != memory_id and other.draft.content_key == key), None)
            if duplicate is not None:
                raise MemoryConflictError(f"Memory content already exists: {duplicate.filename}", current=record)
            metadata, _ = parse_frontmatter(documents[record.filename].decode("utf-8"))
            metadata["updated_via"] = via
            document = render_memory_document(draft, metadata).encode("utf-8")
            self._commit(root, documents, {record.filename: document})
            return read_memory_record(record.filename, document)

    def set_status(self, memory_id: str, status: str, *, expected_revision: str) -> MemoryRecord:
        if status not in MEMORY_STATUSES:
            raise ValueError(f"Unknown memory status: {status}")
        root = self.root
        if root is None or not root.is_dir():
            return self._require_revision(None, memory_id, expected_revision)
        with self._write_lock(root):
            documents = self._documents(root)
            record = self._require_revision(self._find(self._records(documents), memory_id), memory_id, expected_revision)
            if record.status == status:
                return record
            metadata = {"status": status, "updated_via": "manual"}
            document = set_memory_metadata(documents[record.filename].decode("utf-8"), metadata).encode("utf-8")
            self._commit(root, documents, {record.filename: document})
            return read_memory_record(record.filename, document)

    def delete(self, memory_id: str, *, expected_revision: str) -> MemoryRecord:
        root = self.root
        if root is None or not root.is_dir():
            return self._require_revision(None, memory_id, expected_revision)
        with self._write_lock(root):
            documents = self._documents(root)
            record = self._require_revision(self._find(self._records(documents), memory_id), memory_id, expected_revision)
            self._commit(root, documents, {record.filename: None})
            return record

    def upgrade_legacy(self, expected_revisions: Mapping[str, str]) -> tuple[MemoryRecord, ...]:
        if not expected_revisions:
            return ()
        root = self.root
        if root is None or not root.is_dir():
            raise MemoryConflictError("The memory directory no longer exists")
        with self._write_lock(root):
            documents = self._documents(root)
            records = {record.filename: record for record in self._records(documents)}
            occupied = {record.id for record in records.values()}
            changes = {}
            for filename, revision in expected_revisions.items():
                record = records.get(filename)
                if record is not None and record.id is not None:
                    continue
                record = self._require_revision(record, filename, revision)
                memory_id = self._allocate_id(root, occupied)
                occupied.add(memory_id)
                metadata = {"id": memory_id, "status": record.status, "created_via": "legacy", "updated_via": "legacy"}
                changes[filename] = set_memory_metadata(documents[filename].decode("utf-8"), metadata).encode("utf-8")
            if changes:
                self._commit(root, documents, changes)
            return self._records(changes)

    def merge(self, draft: MemoryDraft, *, expected_revisions: Mapping[str, str]) -> MemoryRecord:
        draft.validate()
        if len(expected_revisions) < 2:
            raise ValueError("A memory merge requires at least two distinct source IDs")
        root = self.root
        if root is None or not root.is_dir():
            raise MemoryConflictError("The memory directory no longer exists")
        with self._write_lock(root):
            documents = self._documents(root)
            records = self._records(documents)
            changes = {}
            for memory_id, revision in expected_revisions.items():
                record = self._require_revision(self._find(records, memory_id), memory_id, revision)
                if record.status != "active":
                    raise MemoryConflictError(f"Memory is disabled: {memory_id}", current=record)
                changes[record.filename] = None
            key = draft.content_key
            duplicate = next((record for record in records if record.filename not in changes and record.draft.content_key == key), None)
            if duplicate is not None:
                raise MemoryConflictError(f"Memory content already exists: {duplicate.filename}", current=duplicate)
            record, document = self._create_record(root, records, draft, "auto", tuple(expected_revisions))
            changes[record.filename] = document
            self._commit(root, documents, changes)
            return record

    def write_memory_file(self, name: str, mem_type: str, description: str, body: str) -> Path:
        MemoryDraft(name, mem_type, description, body).validate()
        filename = f"{memory_slug(name)}.md"
        if filename.casefold() == INDEX_NAME.casefold():
            raise ValueError("The memory index is not a memory record")
        root = self._write_root()
        with self._write_lock(root):
            documents = self._documents(root)
            existing = {os.path.normcase(name): name for name in documents}
            filename = existing.get(os.path.normcase(filename), filename)
            path = self._memory_path(root, filename)
            old = documents.get(filename)
            if old is not None:
                record = read_memory_record(filename, old)
                if record.id is not None or record.status != "active":
                    raise MemoryConflictError(f"Memory requires a versioned update: {filename}")
            document = memory_document(name, mem_type, description, body).encode("utf-8")
            self._commit(root, documents, {filename: document})
        return path

    def rebuild_memory_index(self) -> None:
        root = self._write_root()
        with self._write_lock(root):
            self._commit(root, self._documents(root), {})

    @staticmethod
    def _legacy_listing(records) -> list[dict]:
        return [
            {**record.draft.metadata(), "body": record.body.strip(), "filename": record.filename}
            for record in records if record.status == "active"
        ]

    def list_memory_files(self) -> list[dict]:
        return self._legacy_listing(self.snapshot())

    def replace_memory_files(self, records, consolidated) -> bool:
        """Apply a legacy consolidation only to an unchanged, unmanaged catalog."""
        root = self.root
        if root is None or not root.is_dir():
            return False
        with self._write_lock(root):
            documents = self._documents(root)
            current = self._records(documents)
            if self._legacy_listing(current) != records or any(
                record.id is not None or record.status != "active" for record in current
            ):
                return False
            filenames = {os.path.normcase(name): name for name in documents}
            changes = dict.fromkeys(documents)
            for record in consolidated:
                name = f"{memory_slug(record['name'])}.md"
                name = filenames.get(os.path.normcase(name), name)
                self._memory_path(root, name)
                changes[name] = memory_document(record["name"], record["type"], record["description"], record["body"]).encode("utf-8")
            self._commit(root, documents, changes)
        return True
