"""Local snapshots of the bytes that a conversation sends as attachments."""

from contextlib import contextmanager, suppress
from contextvars import ContextVar
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile, TemporaryDirectory

from ..infrastructure.agent_home import StorageError, checked_path
from .attachments import AttachmentError, AttachmentRef


def attachment_refs(messages):
    """Yield references in conversation order, retaining their message positions."""
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "attachment":
                yield AttachmentRef.from_dict(block["ref"])


class AttachmentStore:
    def __init__(self, root: Path | None = None):
        self._root = root
        self._temporary = None
        self._skipped = ContextVar("skipped_attachments", default=frozenset())

    @contextmanager
    def skip(self, ids):
        token = self._skipped.set(frozenset(ids))
        try:
            yield
        finally:
            self._skipped.reset(token)

    def is_skipped(self, ref):
        return ref.attachment_id in self._skipped.get()

    def _path(self, ref, *, create=False):
        if not re.fullmatch(r"[a-f0-9]{32}", ref.attachment_id):
            raise AttachmentError("附件标识无效。")
        if self._root is None:
            if not create:
                raise AttachmentError(f"找不到附件快照：{ref.name}。")
            self._temporary = TemporaryDirectory(prefix="pyagent-attachments-")
            self._root = Path(self._temporary.name)
        checked_path(self._root, directory=True)
        if create:
            self._root.mkdir(exist_ok=True)
        return checked_path(self._root / ref.attachment_id)

    def available(self, ref):
        try:
            self.read(ref)
            return True
        except AttachmentError:
            return False

    def read(self, ref):
        try:
            with self._path(ref).open("rb") as handle:
                digest = handle.read(65)
                data = handle.read(ref.size + 1)
        except (OSError, StorageError):
            raise AttachmentError(f"找不到可读取的附件快照：{ref.name}。") from None
        if len(data) != ref.size or digest != sha256(data).hexdigest().encode("ascii") + b"\n":
            raise AttachmentError(f"附件快照已损坏：{ref.name}。")
        return data

    def write(self, prepared):
        ref, data = prepared.ref, prepared.data
        if len(data) != ref.size:
            raise AttachmentError(f"附件大小与草稿不一致：{ref.name}。")
        temporary = None
        try:
            path = self._path(ref, create=True)
            if path.exists():
                if self.read(ref) != data:
                    raise AttachmentError(f"附件快照与草稿不一致：{ref.name}。")
                return ref
            with NamedTemporaryFile(dir=path.parent, prefix=".attachment-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(sha256(data).hexdigest().encode("ascii") + b"\n")
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except (OSError, StorageError):
            raise AttachmentError(f"无法保存附件快照：{ref.name}。") from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
        return ref

    def discard(self, ref):
        with suppress(OSError, StorageError, AttachmentError):
            self._path(ref).unlink(missing_ok=True)

    def close(self):
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = self._root = None
