"""Central user data storage, independent of the project working directory."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from uuid import uuid4

from .locking import file_lock


WORKSPACE_ID = re.compile(r"[a-f0-9]{32}")
SOURCE_ROOT = Path(__file__).resolve().parents[3]
STORAGE_KINDS = {
    "traces": ("state", "traces"),
    "usage": ("state", "usage"),
    "memory": ("state", "memory"),
    "tasks": ("state", "tasks"),
    "tool-results": ("artifacts", "tool-results"),
    "transcripts": ("artifacts", "transcripts"),
}


class StorageError(ValueError):
    """A local storage failure safe to show at the CLI."""


def checked_path(path: Path, *, directory: bool = False) -> Path:
    """Reject existing links and reparse points before opening managed paths."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            # No descendant can exist until this component is created.
            break
        except OSError as exc:
            raise StorageError(f"无法访问用户数据路径：{component}") from exc
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise StorageError(f"用户数据路径不能使用链接或重解析点：{component}")
        if component == path and not directory:
            matches_type = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        else:
            matches_type = stat.S_ISDIR(info.st_mode)
        if not matches_type:
            raise StorageError(f"用户数据路径类型无效：{component}")
    return path


def atomic_json(path: Path, value) -> None:
    """Publish complete JSON using a temporary file in the destination directory."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                # A Windows reader can briefly prevent replacing the destination.
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(0.01)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class WorkspaceEntry:
    id: str
    root: Path
    name: str | None = None


def _workspace_key(path: Path) -> str:
    return os.path.normcase(str(path))


def _validate_id(workspace_id: str) -> None:
    if not isinstance(workspace_id, str) or not WORKSPACE_ID.fullmatch(workspace_id):
        raise StorageError("工作区 ID 格式无效。")


def _validate_name(name: str | None) -> None:
    if name is not None and (not isinstance(name, str) or not name.strip() or not name.isprintable()):
        raise StorageError("工作区名称必须包含可显示的文字。")


class AgentHome:
    def __init__(self, root: Path):
        # Preserve links for checked_path to reject instead of resolving through them.
        self.root = Path(os.path.abspath(Path(root).expanduser()))
        self.registry_path = self.root / "workspaces.json"
        self.lock_path = self.root / "workspaces.lock"

    def entries(self) -> list[WorkspaceEntry]:
        try:
            payload = json.loads(checked_path(self.registry_path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StorageError("无法读取工作区登记文件 workspaces.json。") from exc
        if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int
                or payload["schema_version"] != 1 or not isinstance(payload.get("workspaces"), list)):
            raise StorageError("工作区登记文件 workspaces.json 格式无效。")
        entries, ids, roots = [], set(), set()
        for record in payload["workspaces"]:
            try:
                entry = self._parse_entry(record)
                key = _workspace_key(entry.root)
                if entry.id in ids or key in roots:
                    raise StorageError("工作区 ID 或路径重复。")
            except StorageError as exc:
                raise StorageError(f"工作区登记文件 workspaces.json 格式无效。{exc}") from exc
            ids.add(entry.id)
            roots.add(key)
            entries.append(entry)
        return entries

    @staticmethod
    def _parse_entry(record) -> WorkspaceEntry:
        if not isinstance(record, dict) or not isinstance(record.get("root"), str):
            raise StorageError("工作区路径无效。")
        root = Path(record["root"])
        # Validate the recorded form without requiring the project to still exist.
        if (not root.is_absolute() or "\0" in record["root"]
                or _workspace_key(root) != _workspace_key(Path(os.path.abspath(root)))):
            raise StorageError("工作区路径无效。")
        workspace_id, name = record.get("id"), record.get("name")
        _validate_id(workspace_id)
        _validate_name(name)
        return WorkspaceEntry(workspace_id, root, name)

    def _write(self, entries: list[WorkspaceEntry]) -> None:
        records = [{"id": entry.id, "root": str(entry.root), "name": entry.name} for entry in entries]
        atomic_json(checked_path(self.registry_path), {"schema_version": 1, "workspaces": records})

    def lookup(self, root: Path) -> WorkspaceEntry | None:
        key = _workspace_key(Path(root).resolve())
        return next((entry for entry in self.entries() if _workspace_key(entry.root) == key), None)

    def register(self, root: Path) -> WorkspaceEntry:
        root = Path(root).resolve()
        key = _workspace_key(root)
        try:
            with file_lock(checked_path(self.lock_path)):
                entries = self.entries()
                found = next((entry for entry in entries if _workspace_key(entry.root) == key), None)
                if found is not None:
                    return found
                entry = WorkspaceEntry(uuid4().hex, root)
                self._write([*entries, entry])
                return entry
        except OSError as exc:
            raise StorageError("无法写入工作区登记文件 workspaces.json。") from exc

    def by_id(self, workspace_id: str) -> WorkspaceEntry | None:
        _validate_id(workspace_id)
        return next((entry for entry in self.entries() if entry.id == workspace_id), None)

    def rename(self, workspace_id: str, name: str | None) -> WorkspaceEntry:
        _validate_id(workspace_id)
        _validate_name(name)
        if self.by_id(workspace_id) is None:
            raise StorageError("找不到该工作区。")
        try:
            with file_lock(checked_path(self.lock_path)):
                entries = self.entries()
                for index, entry in enumerate(entries):
                    if entry.id == workspace_id:
                        entries[index] = WorkspaceEntry(entry.id, entry.root, name.strip() if name else None)
                        self._write(entries)
                        return entries[index]
        except OSError as exc:
            raise StorageError("无法更新工作区登记文件 workspaces.json。") from exc
        raise StorageError("找不到该工作区。")

    def directory(self, entry: WorkspaceEntry) -> Path:
        _validate_id(entry.id)
        return checked_path(self.root / "workspaces" / entry.id, directory=True)

    def data_directory(self, entry: WorkspaceEntry, kind: str) -> Path:
        try:
            parts = STORAGE_KINDS[kind]
        except KeyError:
            raise StorageError(f"未知的工作区数据类型：{kind}") from None
        return checked_path(self.directory(entry).joinpath(*parts), directory=True)


def resolve_agent_home(explicit, environ=os.environ) -> AgentHome:
    chosen = explicit or environ.get("PYAGENT_HOME")
    if chosen:
        return AgentHome(Path(chosen))
    if (SOURCE_ROOT / "pyproject.toml").is_file():
        try:
            value = (SOURCE_ROOT / ".pyagent-path").read_text(encoding="utf-8-sig").strip()
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError) as exc:
            raise StorageError("无法读取本机用户数据目录配置 .pyagent-path。") from exc
        else:
            if value:
                return AgentHome(SOURCE_ROOT / Path(value).expanduser())
    return AgentHome(Path.home() / ".pyagent")


@dataclass(frozen=True)
class RegisteredWorkspaceReader:
    """Read a registered workspace's data even when its project path has moved."""

    home: AgentHome
    entry: WorkspaceEntry

    def read_dir(self, kind: str) -> Path:
        return self.home.data_directory(self.entry, kind)


class WorkspaceStorage:
    def __init__(self, home: AgentHome, workspace: Path):
        self.home, self.workspace = home, Path(workspace).resolve()

    def workspace_entry(self, create: bool = False) -> WorkspaceEntry | None:
        entry = self.home.lookup(self.workspace)
        return self.home.register(self.workspace) if entry is None and create else entry

    def _directory(self, kind: str, *, create: bool) -> Path | None:
        if kind not in STORAGE_KINDS:
            raise StorageError(f"未知的工作区数据类型：{kind}")
        entry = self.workspace_entry(create=create)
        if entry is None:
            return None
        return self.home.data_directory(entry, kind)

    def read_dir(self, kind: str) -> Path | None:
        return self._directory(kind, create=False)

    def write_dir(self, kind: str) -> Path:
        path = self._directory(kind, create=True)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"无法创建工作区数据目录：{path}") from exc
        return checked_path(path, directory=True)
