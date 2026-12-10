"""Discover workspace Skills and expose their text through load_skill."""

from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from threading import RLock

import yaml

from ..infrastructure.agent_home import StorageError, WorkspaceStorage, checked_path
from ..tools.base import Tool, object_schema
from .skill_preferences import SkillPreferences, valid_skill_id, valid_skill_name


_REFERENCE_SUFFIXES = {".md", ".markdown", ".txt", ".text"}


def parse_frontmatter(text, *, strict=False):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    closing = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if closing is None:
        if strict:
            raise ValueError("SKILL.md has unclosed YAML front matter")
        return {}, text
    try:
        meta = yaml.safe_load("".join(lines[1:closing]))
    except (yaml.YAMLError, ValueError, TypeError, KeyError, IndexError,
            AttributeError, OverflowError, RecursionError):
        if strict:
            raise ValueError("SKILL.md has invalid YAML front matter") from None
        meta = None
    if strict and meta is not None and not isinstance(meta, dict):
        raise ValueError("SKILL.md front matter must be a mapping")
    return meta if isinstance(meta, dict) else {}, "".join(lines[closing + 1:]).strip()


@dataclass(frozen=True)
class SkillStatus:
    name: str
    source: str
    qualified_name: str
    description: str
    enabled: bool
    is_default: bool


@dataclass(frozen=True)
class SkillDefaultChange:
    name: str
    previous: str | None
    current: str | None


@dataclass(frozen=True)
class SkillReloadResult:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    default_changes: tuple[SkillDefaultChange, ...]
    issues: tuple[str, ...]
    notices: tuple[str, ...]


@dataclass(frozen=True)
class _Skill:
    name: str
    source: str
    description: str
    manifest: Path
    content: str
    references: dict[str, str]
    version: str

    @property
    def qualified_name(self):
        return f"{self.source}:{self.name}"


@dataclass(frozen=True)
class _SkillSnapshot:
    skills: dict[str, _Skill]
    disabled: frozenset[str]
    defaults: dict[str, str]
    revision: int


def _read_text(path: Path) -> str:
    checked_path(path)
    # Check the opened file before reading. O_NONBLOCK avoids waiting on a FIFO
    # substituted between pathname validation and opening on POSIX.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "r", encoding="utf-8") as handle:
        opened = os.fstat(handle.fileno())
        checked_path(path)
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or not os.path.samestat(opened, path.lstat()):
            raise ValueError("file changed while being opened")
        return handle.read()


def _is_link(info: os.stat_result) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _issue(source: str, path: Path, error: Exception) -> str:
    detail = "无法读取 UTF-8 文本" if isinstance(error, UnicodeError) else str(error)
    return f"[{source}] {path} — {detail}"


def _is_excluded(path: Path, excluded_root: Path | None) -> bool:
    return excluded_root is not None and path.is_relative_to(excluded_root)


def _read_references(directory: Path, source: str, issues: list[str], excluded_root: Path | None) -> dict[str, str]:
    references = {}
    roots = [directory / "references"]
    while roots:
        root = roots.pop()
        if _is_excluded(root, excluded_root):
            continue
        try:
            paths = sorted(checked_path(root, directory=True).iterdir())
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            issues.append(_issue(source, root, exc))
            continue
        for path in paths:
            if _is_excluded(path, excluded_root):
                continue
            try:
                info = path.lstat()
                if _is_link(info):
                    raise ValueError("Skill references cannot use links or reparse points")
                if stat.S_ISDIR(info.st_mode):
                    roots.append(path)
                elif path.suffix.lower() in _REFERENCE_SUFFIXES:
                    relative = path.relative_to(directory).as_posix()
                    if _reference_path(relative) != relative:
                        raise ValueError("Skill reference names cannot contain backslashes")
                    references[relative] = _read_text(path)
            except (OSError, ValueError) as exc:
                issues.append(_issue(source, path, exc))
    return references


def _skill_directories(root: Path, source: str, issues: list[str], excluded_root: Path | None):
    if _is_excluded(root, excluded_root):
        return
    try:
        children = sorted(checked_path(root, directory=True).iterdir())
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        issues.append(_issue(source, root, exc))
        return
    for child in children:
        if _is_excluded(child / "SKILL.md", excluded_root):
            continue
        try:
            info = child.lstat()
            if _is_link(info):
                raise ValueError("Skill directories cannot use links or reparse points")
            if stat.S_ISDIR(info.st_mode):
                yield child
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            issues.append(_issue(source, child, exc))


def _scan(root: Path, source: str, issues: list[str], *, strict: bool, excluded_root: Path | None):
    # Earlier levels keep priority over grouped skills with the same name.
    groups = deque([root])
    while groups:
        for child in _skill_directories(groups.popleft(), source, issues, excluded_root):
            manifest = child / "SKILL.md"
            try:
                content = _read_text(manifest)
                meta, body = parse_frontmatter(content, strict=strict)
                name = meta.get("name")
                name = name.strip() if isinstance(name, str) and name.strip() else child.name
                if strict and not valid_skill_name(name):
                    raise ValueError("SKILL.md name must be a single name without a source or path")
                description = meta.get("description")
                if isinstance(description, str):
                    description = " ".join(description.split()) if strict else description.strip()
                else:
                    description = body.split("\n", 1)[0].lstrip("#").strip()
                references = _read_references(child, source, issues, excluded_root)
                version = sha256(json.dumps([content, sorted(references.items())], ensure_ascii=False).encode("utf-8"))
                yield _Skill(name, source, description, manifest, content, references, version.hexdigest())
            except FileNotFoundError:
                if source == "global":
                    groups.append(child)
            except (OSError, ValueError, RecursionError) as exc:
                issues.append(_issue(source, manifest, exc))


def _reference_path(path: str) -> str:
    if not isinstance(path, str) or not path.isprintable():
        raise ValueError("Use a relative Markdown or text path under references/.")
    path = path.replace("\\", "/")
    parts = path.split("/")
    if (len(parts) < 2 or parts[0] != "references" or any(part in {"", ".", ".."} or ":" in part for part in parts)
            or Path(parts[-1]).suffix.lower() not in _REFERENCE_SUFFIXES):
        raise ValueError("Use a relative Markdown or text path under references/.")
    return path


class SkillCatalog:
    """Share discovered versions and preferences while consumers track their own reads."""

    def __init__(self, directories=()):
        self._lock = RLock()
        self._legacy_roots = [Path(os.path.abspath(directory)) for directory in directories]
        self._workspace = None
        self._builtin_root = None
        self._storage = None
        self._preferences = None
        self._preferences_issue = None
        self._disabled = set()
        self._skills = {}
        self._revision = 0
        self._changed = {}
        self._removed = {}
        self._default_changes = {}
        self._scan_issues = ()
        self.notices = ()
        self._default_view = self.view()
        if self._legacy_roots:
            self._rescan()

    @classmethod
    def for_workspace(cls, root: Path, builtin_root: Path, storage: WorkspaceStorage | None = None) -> "SkillCatalog":
        catalog = cls()
        catalog._workspace = Path(root).resolve()
        catalog._builtin_root = Path(os.path.abspath(builtin_root))
        if storage is not None:
            if storage.workspace != catalog._workspace:
                raise ValueError("Skill storage must belong to the selected workspace.")
            catalog._storage = storage
            catalog._preferences = SkillPreferences(storage)
        catalog._rescan()
        return catalog

    @property
    def issues(self) -> tuple[str, ...]:
        return (*self._scan_issues, self._preferences_issue) if self._preferences_issue else self._scan_issues

    @property
    def records(self) -> dict[str, dict[str, str]]:
        """Expose enabled defaults in the shape used by the original catalog API."""
        with self._lock:
            records = {}
            for name, qualified in self._defaults().items():
                skill = self._skills[qualified]
                records[name] = {"name": name, "description": skill.description, "content": skill.content}
            return records

    def scan(self, root: Path):
        """Add a directory to a catalog constructed with the original API."""
        with self._lock:
            if self._workspace is not None:
                raise ValueError("Use reload() to rescan a workspace Skill catalog.")
            self._legacy_roots.append(Path(os.path.abspath(root)))
            self._rescan()

    def _sources(self, issues: list[str]) -> list[tuple[str, Path]]:
        if self._workspace is None:
            return [("project", root) for root in self._legacy_roots]
        project_roots = [self._workspace / ".pyagent" / "skills", self._workspace / "skills"]
        roots, notices = [], []
        global_root = self._storage.home.root / "skills" if self._storage is not None else None
        excluded_root = self._excluded_root("project")
        comparable_global_root = None
        if global_root is not None:
            try:
                comparable_global_root = checked_path(global_root, directory=True).resolve()
            except (OSError, ValueError, RuntimeError):
                # The global scan reports the unavailable source without hiding project entries.
                pass
        for project_root in project_roots:
            if comparable_global_root is not None:
                try:
                    if checked_path(project_root, directory=True).resolve() == comparable_global_root:
                        relative = project_root.relative_to(self._workspace).as_posix()
                        notices.append(f"项目 {relative} 与全局技能目录重合，仅作为 global 来源。")
                        continue
                except (OSError, ValueError, RuntimeError) as exc:
                    issues.append(_issue("project", project_root, exc))
                    continue
            if not _is_excluded(project_root, excluded_root):
                roots.append(("project", project_root))
        if global_root is not None:
            roots.append(("global", global_root))
        roots.append(("builtin", self._builtin_root))
        self.notices = tuple(notices)
        return roots

    def _rescan(self):
        skills, issues = {}, []
        strict = self._workspace is not None
        for source, root in self._sources(issues):
            for skill in _scan(root, source, issues, strict=strict, excluded_root=self._excluded_root(source)):
                if strict:
                    selected = skills.setdefault(skill.qualified_name, skill)
                    if source == "global" and selected is not skill:
                        issues.append(f"[global] {skill.manifest} — 同名技能 {skill.qualified_name} 已使用 {selected.manifest}")
                else:
                    skills[skill.qualified_name] = skill
        self._skills = skills
        self._scan_issues = tuple(issues)
        if self._preferences is not None:
            try:
                self._disabled = self._preferences.disabled()
            except StorageError as exc:
                self._preferences_issue = str(exc)
            else:
                self._preferences_issue = None

    def _excluded_root(self, source: str) -> Path | None:
        if self._storage is None or source == "global":
            return None
        root = self._storage.home.root
        try:
            return checked_path(root, directory=True).resolve()
        except (OSError, ValueError, RuntimeError):
            # Keep the configured boundary without excluding the target of a forbidden link.
            return root

    def _defaults(self) -> dict[str, str]:
        defaults = {}
        for qualified_name, skill in self._skills.items():
            if qualified_name not in self._disabled:
                defaults.setdefault(skill.name, qualified_name)
        return defaults

    def entries(self) -> tuple[SkillStatus, ...]:
        with self._lock:
            defaults = self._defaults()
            return tuple(
                SkillStatus(skill.name, skill.source, qualified, skill.description, qualified not in self._disabled,
                            defaults.get(skill.name) == qualified)
                for qualified, skill in self._skills.items()
            )

    def _track_defaults(self, previous: dict[str, str]) -> tuple[SkillDefaultChange, ...]:
        current = self._defaults()
        changes = tuple(
            SkillDefaultChange(name, previous.get(name), current.get(name))
            for name in sorted(previous.keys() | current.keys()) if previous.get(name) != current.get(name)
        )
        for change in changes:
            if change.previous is not None or change.name in self._default_changes:
                self._default_changes[change.name] = self._revision
        return changes

    def reload(self) -> SkillReloadResult:
        with self._lock:
            previous, defaults = self._skills, self._defaults()
            self._rescan()
            self._revision += 1
            added = tuple(sorted(self._skills.keys() - previous.keys()))
            removed = tuple(sorted(previous.keys() - self._skills.keys()))
            changed = tuple(sorted(
                name for name in previous.keys() & self._skills.keys()
                if (previous[name].manifest, previous[name].version)
                != (self._skills[name].manifest, self._skills[name].version)
            ))
            for name in removed:
                self._changed.pop(name, None)
                self._removed[name] = self._revision
            for name in added:
                if self._removed.pop(name, None) is not None:
                    self._changed[name] = self._revision
            for name in changed:
                self._changed[name] = self._revision
            defaults = self._track_defaults(defaults)
            return SkillReloadResult(added, changed, removed, defaults, self.issues, self.notices)

    def _set_enabled(self, qualified_name: str, *, enabled: bool) -> bool:
        if not valid_skill_id(qualified_name):
            raise ValueError("Skill requires a source-qualified name, such as project:code-review.")
        with self._lock:
            if qualified_name not in self._skills:
                raise ValueError(f"Skill not found: {qualified_name}")
            defaults = self._defaults()
            if self._preferences is not None:
                self._disabled, changed = self._preferences.set_enabled(qualified_name, enabled=enabled)
                self._preferences_issue = None
            else:
                changed = (qualified_name in self._disabled) == enabled
                if enabled:
                    self._disabled.discard(qualified_name)
                else:
                    self._disabled.add(qualified_name)
            self._revision += 1
            self._track_defaults(defaults)
            return changed

    def enable(self, qualified_name: str) -> bool:
        return self._set_enabled(qualified_name, enabled=True)

    def disable(self, qualified_name: str) -> bool:
        return self._set_enabled(qualified_name, enabled=False)

    def view(self) -> "SkillView":
        return SkillView(self)

    def catalog(self):
        return self._default_view.catalog()

    def load(self, name, path=None):
        return self._default_view.load(name, path)

    def tools(self):
        return self._default_view.tools()


class SkillView:
    """A model context's view of shared Skills and revision reminders."""

    def __init__(self, catalog: SkillCatalog):
        self._shared = catalog
        self._reads = {}
        self._model_snapshot = None

    def _snapshot(self):
        shared = self._shared
        # Reload publishes a new mapping, so existing snapshots retain the scanned files and references.
        return _SkillSnapshot(shared._skills, frozenset(shared._disabled), shared._defaults(), shared._revision)

    def catalog(self, *, pin_for_tools=False):
        """Render the live catalog and optionally keep that snapshot for this model request's tools."""
        shared = self._shared
        with shared._lock:
            snapshot = self._snapshot()
            self._model_snapshot = snapshot if pin_for_tools else None
            lines = []
            defaults = snapshot.defaults
            for qualified, skill in snapshot.skills.items():
                if qualified in snapshot.disabled:
                    continue
                label = skill.name
                if shared._workspace is not None:
                    role = "default" if defaults.get(skill.name) == qualified else "alternate"
                    label += f" [{qualified}; {role}]"
                refresh = " Re-read SKILL.md before use." if self._pending(qualified, shared._changed.get(qualified)) else ""
                lines.append(f"- {label}: {skill.description}{refresh}")
            for qualified, revision in sorted(shared._removed.items()):
                default = defaults.get(qualified.partition(":")[2])
                if self._pending(default, revision):
                    lines.append(f"- {qualified} was removed. {self._fallback(default)}")
            for name, revision in sorted(shared._default_changes.items()):
                default = defaults.get(name)
                if self._pending(default, revision):
                    lines.append(f"- The default for {name} changed. {self._fallback(default)}")
            return "\n".join(lines) or "(no skills found)"

    def _pending(self, qualified_name: str | None, revision: int | None) -> bool:
        return revision is not None and self._reads.get(qualified_name, -1) < revision

    @staticmethod
    def _fallback(qualified_name: str | None) -> str:
        if qualified_name is None:
            return "No enabled version is available."
        return f"Current default: {qualified_name}. Re-read SKILL.md before use."

    def load(self, name, path=None):
        shared = self._shared
        with shared._lock:
            if not isinstance(name, str):
                return "Skill name must be a string."
            snapshot = self._model_snapshot or self._snapshot()
            defaults = snapshot.defaults
            qualified = name if name in snapshot.skills or valid_skill_id(name) else defaults.get(name)
            skill = snapshot.skills.get(qualified)
            if skill is None:
                available = defaults if shared._workspace is None else (
                    key for key in snapshot.skills if key not in snapshot.disabled
                )
                return f"Skill not found: {name}. Available: {', '.join(available) or '(none)'}"
            if qualified in snapshot.disabled:
                return f"Skill is disabled: {qualified}. {self._fallback(defaults.get(skill.name))}"
            try:
                # Continue serving the scan snapshot after a deletion, while rejecting newly substituted links.
                if path is not None:
                    reference = _reference_path(path)
                    target = skill.manifest.parent / reference
                    if _is_excluded(target, shared._excluded_root(skill.source)):
                        return f"Skill reference is unavailable: {reference} ({qualified})."
                    checked_path(target)
                    if reference not in skill.references:
                        return f"Skill reference is unavailable: {reference} ({qualified})."
                    return skill.references[reference]
                checked_path(skill.manifest)
            except (OSError, ValueError) as exc:
                return f"Cannot load {qualified}: {exc}"
            self._reads[qualified] = snapshot.revision
            return skill.content

    def tools(self):
        return [Tool(
            "load_skill",
            "Load a Skill's SKILL.md or a Markdown or text file under its references/ directory.",
            object_schema({
                "name": {"type": "string", "description": "Skill name or source:name, such as global:pdf."},
                "path": {"type": "string", "description": "Optional relative path, such as references/checklist.md."},
            }, ["name"]),
            self.load,
        )]
