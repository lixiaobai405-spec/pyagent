"""Before-image journal for one locked memory directory."""

import base64
import json
import os
from pathlib import Path
import time

from ...infrastructure.agent_home import StorageError, checked_path


_JOURNAL = ".memory-journal.json"
_STAGING = ".memory-stage"


def read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _sync_directory(root: Path) -> None:
    if os.name != "nt":
        descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _publish(path: Path, data: bytes | None) -> None:
    if data is None:
        path.unlink(missing_ok=True)
        return
    staging = checked_path(path.parent / _STAGING)
    try:
        with staging.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):
            try:
                os.replace(staging, path)
                return
            except PermissionError:
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(0.01)
    finally:
        staging.unlink(missing_ok=True)


def _write_journal(root: Path, value: dict) -> None:
    _publish(checked_path(root / _JOURNAL), json.dumps(value).encode("utf-8"))
    _sync_directory(root)


def _journal(root: Path) -> dict | None:
    data = read_bytes(checked_path(root / _JOURNAL))
    if data is None:
        return None
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise StorageError("Invalid memory transaction journal") from exc
    if not isinstance(value, dict) or value.get("state") not in ("prepared", "committed"):
        raise StorageError("Invalid memory transaction journal")
    return value


def _before_images(journal: dict | None) -> dict[str, bytes | None]:
    if journal is None or journal["state"] == "committed":
        return {}
    records = journal.get("before")
    if not isinstance(records, dict):
        raise StorageError("Invalid memory transaction journal")
    images = {}
    for name, value in records.items():
        if not name.casefold().endswith(".md") or any(char in name for char in "/\\:\0"):
            raise StorageError("Invalid memory transaction filename")
        try:
            images[name] = base64.b64decode(value, validate=True) if value is not None else None
        except (TypeError, ValueError) as exc:
            raise StorageError("Invalid memory transaction content") from exc
    return images


def before_images(root: Path) -> dict[str, bytes | None]:
    """Overlay the last committed bytes while a prepared transaction remains."""
    return _before_images(_journal(root))


def _clear(root: Path) -> None:
    checked_path(root / _STAGING).unlink(missing_ok=True)
    checked_path(root / _JOURNAL).unlink(missing_ok=True)
    _sync_directory(root)


def recover(root: Path) -> None:
    journal = _journal(root)
    if journal is None and not checked_path(root / _STAGING).exists():
        return
    for name, content in _before_images(journal).items():
        path = checked_path(root / name)
        if read_bytes(path) != content:
            _publish(path, content)
    _sync_directory(root)
    _clear(root)


def commit(root: Path, changes: dict[str, bytes | None]) -> None:
    """Publish the changed records and the catalog under the workspace lock."""
    paths = {checked_path(root / name): content for name, content in changes.items()}
    originals = {path: read_bytes(path) for path in paths}
    before = {
        path.name: base64.b64encode(content).decode("ascii") if content is not None else None
        for path, content in originals.items()
    }
    try:
        _write_journal(root, {"state": "prepared", "before": before})
        for path, content in paths.items():
            if content != originals[path]:
                _publish(path, content)
        _sync_directory(root)
        _write_journal(root, {"state": "committed"})
    except Exception:
        journal = _journal(root)
        if journal is None or journal["state"] != "committed":
            recover(root)
            raise
    try:
        _clear(root)
    except OSError:
        # The commit marker already made the new version visible. A later
        # writer can remove the marker if Windows briefly holds it open.
        pass
