"""Built-in MCP choices stored separately from active session connections."""

from dataclasses import dataclass
import json
from pathlib import Path

from ...infrastructure.agent_home import StorageError, WorkspaceStorage, atomic_json, checked_path
from ...infrastructure.locking import file_lock
from .adapter import MCPManager
from .docs import normalize_docs_directory


@dataclass(frozen=True)
class SavedService:
    name: str
    directory: str | None = None


def _saved_service(name: str, directory: str | None = None) -> SavedService:
    if not isinstance(name, str) or name not in MCPManager.MANUAL_TOOLS:
        raise ValueError("仅支持项目已经接入的 MCP 服务。")
    if directory is not None:
        if name != MCPManager.LOCAL_NAME:
            raise ValueError("只有 docs_local 支持文档目录。")
        directory = normalize_docs_directory(directory)
    return SavedService(name, directory)


def _unique_object(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate field")
    return values


class MCPPreferences:
    def __init__(self, storage: WorkspaceStorage):
        self.storage = storage

    def _directory(self, *, create: bool = False) -> Path | None:
        entry = self.storage.workspace_entry(create=create)
        return self.storage.home.directory(entry) if entry is not None else None

    @staticmethod
    def _read(directory: Path) -> dict[str, SavedService]:
        try:
            path = checked_path(directory / "extensions.json")
            payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
            if (not isinstance(payload, dict) or set(payload) != {"schema_version", "services"}
                    or type(payload["schema_version"]) is not int or payload["schema_version"] != 1
                    or not isinstance(payload["services"], list)):
                raise ValueError("invalid extensions schema")
            services = {}
            for record in payload["services"]:
                if (not isinstance(record, dict) or set(record) not in ({"name"}, {"name", "directory"})
                        or ("directory" in record and not isinstance(record["directory"], str))):
                    raise ValueError("invalid extension record")
                service = _saved_service(**record)
                if service.name in services:
                    raise ValueError("duplicate service")
                services[service.name] = service
            return services
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, RecursionError) as exc:
            raise StorageError("无法读取工作区 MCP 清单 extensions.json。") from exc

    @staticmethod
    def _write(directory: Path, services: dict[str, SavedService]) -> None:
        records = []
        for service in services.values():
            record = {"name": service.name}
            if service.directory is not None:
                record["directory"] = service.directory
            records.append(record)
        atomic_json(checked_path(directory / "extensions.json"), {"schema_version": 1, "services": records})

    def list(self) -> list[SavedService]:
        directory = self._directory()
        return list(self._read(directory).values()) if directory is not None else []

    def save(self, name: str, directory: str | None = None) -> SavedService:
        service = _saved_service(name, directory)
        root = self._directory(create=True)
        try:
            with file_lock(checked_path(root / "extensions.lock")):
                services = self._read(root)
                services[name] = service
                self._write(root, services)
        except OSError as exc:
            raise StorageError("无法更新工作区 MCP 清单 extensions.json。") from exc
        return service

    def remove(self, name: str) -> bool:
        _saved_service(name)
        root = self._directory()
        if root is None or name not in self._read(root):
            return False
        try:
            with file_lock(checked_path(root / "extensions.lock")):
                services = self._read(root)
                if services.pop(name, None) is None:
                    return False
                self._write(root, services)
        except OSError as exc:
            raise StorageError("无法更新工作区 MCP 清单 extensions.json。") from exc
        return True
