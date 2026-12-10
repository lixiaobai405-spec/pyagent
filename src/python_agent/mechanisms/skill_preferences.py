"""Persist disabled Skill versions independently from other workspace settings."""

import json
from pathlib import Path

from ..infrastructure.agent_home import StorageError, WorkspaceStorage, atomic_json, checked_path
from ..infrastructure.locking import file_lock


SKILL_SOURCES = ("project", "global", "builtin")
_PREFERENCES_FILE = "skill-preferences.json"


def valid_skill_name(name: str) -> bool:
    return bool(name) and name.isprintable() and not any(ch.isspace() or ch in ":/\\" for ch in name)


def valid_skill_id(value) -> bool:
    if not isinstance(value, str):
        return False
    source, _, name = value.partition(":")
    return source in SKILL_SOURCES and valid_skill_name(name)


def _unique_object(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate field")
    return values


class SkillPreferences:
    def __init__(self, storage: WorkspaceStorage):
        self.storage = storage

    def _directory(self, *, create: bool = False) -> Path | None:
        entry = self.storage.workspace_entry(create=create)
        return self.storage.home.directory(entry) if entry is not None else None

    @staticmethod
    def _read(directory: Path) -> set[str]:
        try:
            path = checked_path(directory / _PREFERENCES_FILE)
            payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
            if (not isinstance(payload, dict) or set(payload) != {"schema_version", "disabled"}
                    or type(payload["schema_version"]) is not int or payload["schema_version"] != 1
                    or not isinstance(payload["disabled"], list)):
                raise ValueError("invalid preferences schema")
            disabled = payload["disabled"]
            if not all(valid_skill_id(item) for item in disabled) or len(set(disabled)) != len(disabled):
                raise ValueError("invalid disabled Skill IDs")
            return set(disabled)
        except FileNotFoundError:
            return set()
        except (OSError, ValueError, RecursionError) as exc:
            raise StorageError(f"无法读取工作区 Skill 偏好文件 {_PREFERENCES_FILE}。") from exc

    def disabled(self) -> set[str]:
        directory = self._directory()
        return self._read(directory) if directory is not None else set()

    def set_enabled(self, qualified_name: str, *, enabled: bool) -> tuple[set[str], bool]:
        if not valid_skill_id(qualified_name):
            raise ValueError("Skill requires a source-qualified name, such as project:code-review.")
        directory = self._directory(create=not enabled)
        if directory is None:
            return set(), False
        try:
            with file_lock(checked_path(directory / "skill-preferences.lock")):
                disabled = self._read(directory)
                changed = (qualified_name in disabled) == enabled
                if changed:
                    if enabled:
                        disabled.remove(qualified_name)
                    else:
                        disabled.add(qualified_name)
                    atomic_json(checked_path(directory / _PREFERENCES_FILE), {
                        "schema_version": 1, "disabled": sorted(disabled),
                    })
        except OSError as exc:
            raise StorageError(f"无法更新工作区 Skill 偏好文件 {_PREFERENCES_FILE}。") from exc
        return disabled, changed
