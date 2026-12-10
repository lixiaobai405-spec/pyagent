"""Collect bounded, read-only project facts and compare observations in one directory."""

from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
import tomllib
from typing import Literal

from ..infrastructure.workspace import Workspace
from ..tools.repo_map import RepoMap, SENSITIVE_DESCRIPTION, _ignore_directory
from .project_git import GENERATED_DIRECTORIES, SENSITIVE_FILES, SENSITIVE_NAMES, SENSITIVE_SUFFIXES
from .project_git import GitRead, read_git_status
from .trace.privacy import TracePrivacy


MAX_TEXTS = 16
MAX_TEXT_BYTES = 64 * 1024
MAX_DIRECTORY_ENTRIES = 128
MAX_MODULES = 24
MAX_PYTHON_FILES = 12
MODULE_CONTAINERS = ("apps", "packages", "services")
DOCUMENTATION = {"doc", "docs", "documentation"}
README_NAMES = ("README.md", "README", "README.rst", "README.txt", "README.markdown", "AGENTS.md")
MANIFESTS = {
    "pyproject.toml": "Python", "package.json": "JavaScript / TypeScript",
    "Cargo.toml": "Rust / Cargo", "go.mod": "Go", "pom.xml": "Java / Maven",
    "build.gradle": "Gradle", "build.gradle.kts": "Gradle / Kotlin",
    "requirements.txt": "Python 依赖", "pytest.ini": "Python / pytest", "setup.cfg": "Python / setuptools",
    "setup.py": "Python / setuptools", "Pipfile": "Python / Pipenv",
    "Gemfile": "Ruby", "composer.json": "PHP / Composer", "mix.exs": "Elixir",
    "pnpm-workspace.yaml": "pnpm 工作区", "Makefile": "Make", "Dockerfile": "Docker",
}
COMMAND = re.compile(
    r"(?i)^(?:\$\s+|PS[^>]*>\s*)?(?:&\s+)?"
    r"(?:\.?[\\/]?(?:[^\s\\/]+[\\/])*(?:python(?:3|\.exe)?(?=\s+(?:-|\S+\.py(?:\s|$)))"
    r"|(?:pytest|start\.(?:ps1|cmd)|gradlew)(?=\s|$))"
    r"|(?:uv|npm|pnpm|yarn|bun|node|make|docker(?:-compose)?|cargo|go|mvn|dotnet)\s+\S)"
)
DOC_PATH = re.compile(r"`([^`]+)`|\]\(([^)]+)\)|\b((?:src|apps|packages|services|tests?)/[\w./-]+)")
SCRIPT_ORDER = ("dev", "start", "serve", "build", "test", "check", "lint", "typecheck", "preview")
SCRIPT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,79}")
SENSITIVE_PATH = re.compile(r"(?:^|[-_.])(?:tokens?|api[-_]?keys?)(?:[-_.]|$)", re.IGNORECASE)
PYTHON_ENTRY_FILES = ("__main__.py", "main.py", "cli.py", "app.py", "server.py", "manage.py")
VALIDATION_COMMAND = re.compile(r"(?i)(?:\bpytest\b|\b(?:test|build|check)(?=[:.\s=`]|$))")
START_COMMAND = re.compile(r"(?i)(?:\b(?:start|serve|runserver|dev)(?=[:.\s=`]|$)|\bpython(?:3|\.exe)?\s+-m\s+)")
SETUP_EXAMPLE = re.compile(r"(?i)(?:(?:^|\s)(?:pip|venv|sync|install|examples)(?=[.\s=]|$)|--(?:usage|help|demo|resume)\b)")
PRIVACY = TracePrivacy()


class ProjectOverviewError(RuntimeError):
    """The selected working directory could not be scanned."""


@dataclass(frozen=True)
class SourceObservation:
    path: str
    digest: str | None
    availability: Literal["read", "unavailable", "omitted", "blocked"]


@dataclass(frozen=True)
class ProjectOverview:
    root: Path
    scanned_at: datetime
    text: str
    observations: tuple[SourceObservation, ...]
    git: GitRead
    _complete_directories: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    _missing_paths: frozenset[str] = field(default_factory=frozenset, repr=False)
    _incomplete_sources: bool = field(default=False, repr=False)


def _display(value: str, limit: int = 240) -> str:
    visible = PRIVACY.text(value.replace("\r", "\n"), limit=len(value))
    selected = ["[已隐藏敏感行]" if SENSITIVE_DESCRIPTION.search(line) else line for line in visible.splitlines()]
    text = " ".join(selected).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _cite(path: str) -> str:
    return f"`{_display(path)}`"


def _command_priority(line: str) -> int:
    command = line.partition(" · ")[2] or line
    if VALIDATION_COMMAND.search(command):
        return 0
    if SETUP_EXAMPLE.search(command):
        return 3
    return 1 if START_COMMAND.search(command) else 2


def _bounded_lines(lines: list[str], limit: int, notice: str) -> str:
    complete = "\n".join(lines)
    if len(complete) <= limit:
        return complete
    selected = []
    remaining = limit - len(notice)
    for line in lines:
        if len(line) + 1 > remaining:
            break
        selected.append(line)
        remaining -= len(line) + 1
    return "\n".join([*selected, notice])


def _public_part(part: str) -> bool:
    return (part.isprintable() and not any(char in part for char in '\\/:<>"|?*')
            and not part.endswith((" ", ".")) and not _ignore_directory(part)
            and part.casefold() not in GENERATED_DIRECTORIES | {"generated", "_build"}
            and part.casefold() not in SENSITIVE_FILES
            and Path(part).suffix.casefold() not in SENSITIVE_SUFFIXES
            and not SENSITIVE_NAMES.search(part) and not SENSITIVE_PATH.search(part))


def _link(info: os.stat_result) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


class _OverviewRepoMap(RepoMap):
    def __init__(self, scan: "_SourceScan", sources: dict[Path, os.stat_result]):
        super().__init__(scan.workspace, cwd=lambda: scan.root)
        self.scan = scan
        self.sources = sources

    def _sources(self, directory):
        return iter(self.sources)

    def _read_source(self, file):
        return self.scan.read_bounded(file.relative_to(self.scan.root), self.sources[file])


class _SourceScan:
    def __init__(self, workspace: Workspace, root: Path):
        self.workspace = workspace
        self.root = root
        self.observations: dict[str, SourceObservation] = {}
        self.listings: dict[Path, list[str]] = {}
        self.complete_directories: dict[str, frozenset[str]] = {}
        self.missing_paths: set[str] = set()
        self.notices: list[str] = []
        self.overview: list[str] = []
        self.modules: list[str] = []
        self.python_outline: list[str] = []
        self.commands: list[str] = []
        self.document_paths: dict[Path, str] = {}
        self.python = False
        self.read_count = 0
        self.source_limit = False
        self.incomplete_sources = False

    def inspect(self, relative: Path) -> os.stat_result | None:
        if relative.anchor or not 1 <= len(relative.parts) <= 6 or not all(_public_part(p) for p in relative.parts):
            raise ValueError("Path is outside project overview visibility")
        full_path = self.root / relative
        if self.workspace.is_excluded(full_path):
            raise ValueError("Path is excluded by the workspace")
        path = self.root
        try:
            for part in relative.parts:
                path /= part
                info = path.lstat()
                if _link(info):
                    raise ValueError("Directory or file link")
            return info
        except (FileNotFoundError, NotADirectoryError):
            self.missing_paths.add(os.path.normcase(path.relative_to(self.root).as_posix()))
            return None

    def list_directory(self, relative: Path) -> list[str]:
        if relative not in self.listings:
            try:
                if relative != Path("."):
                    info = self.inspect(relative)
                    if info is None or not stat.S_ISDIR(info.st_mode):
                        return []
                with os.scandir(self.root / relative) as directory:
                    names = [entry.name for entry in islice(directory, MAX_DIRECTORY_ENTRIES + 1)]
            except (OSError, ValueError):
                if relative == Path("."):
                    raise ProjectOverviewError("当前工作目录无法读取。") from None
                self.notices.append(f"{_cite(relative.as_posix())} 不可读取或已过滤。")
                self.incomplete_sources = True
                names = []
            else:
                if len(names) <= MAX_DIRECTORY_ENTRIES:
                    self.complete_directories[relative.as_posix()] = frozenset(os.path.normcase(name) for name in names)
                else:
                    self.notices.append(f"{_cite(relative.as_posix())} 的目录项超过扫描上限。")
                    self.incomplete_sources = True
                    names.pop()
            self.listings[relative] = sorted(names, key=lambda name: (name.casefold(), name))
        return self.listings[relative]

    def read_bounded(self, relative: Path, expected: os.stat_result) -> bytes | None:
        if expected.st_size > MAX_TEXT_BYTES:
            return None
        current = self.inspect(relative)
        if current is None or current.st_nlink != 1 or not os.path.samestat(expected, current):
            raise ValueError("File changed before opening")
        with (self.root / relative).open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if opened.st_nlink != 1 or not os.path.samestat(expected, opened):
                raise ValueError("File changed while opening")
            current = self.inspect(relative)
            if current is None or current.st_nlink != 1 or not os.path.samestat(expected, current):
                raise ValueError("File changed while opening")
            data = handle.read(MAX_TEXT_BYTES + 1)
        return data if len(data) <= MAX_TEXT_BYTES else None

    def read(self, relative: Path) -> str | None:
        name = relative.as_posix()
        try:
            info = self.inspect(relative)
            if info is None:
                return None
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Expected a standalone regular file")
            if self.read_count >= MAX_TEXTS:
                self.source_limit = True
                self.observations[name] = SourceObservation(name, None, "omitted")
                return None
            self.read_count += 1
            data = self.read_bounded(relative, info)
        except ValueError:
            self.observations[name] = SourceObservation(name, None, "blocked")
            self.notices.append(f"{_cite(name)} 已过滤。")
            return None
        except OSError:
            self.observations[name] = SourceObservation(name, None, "unavailable")
            self.notices.append(f"{_cite(name)} 读取失败。")
            return None
        if data is None:
            self.observations[name] = SourceObservation(name, None, "omitted")
            self.notices.append(f"{_cite(name)} 超过 64 KiB，已省略。")
            return None
        try:
            content = data.decode("utf-8-sig")
            if "\0" in content:
                raise UnicodeError("not text")
        except UnicodeError:
            self.observations[name] = SourceObservation(name, None, "unavailable")
            self.notices.append(f"{_cite(name)} 无法作为 UTF-8 文本读取。")
            return None
        self.observations[name] = SourceObservation(name, sha256(data).hexdigest(), "read")
        return content

    def read_directory(self, relative: Path):
        names = {name.casefold(): name for name in self.list_directory(relative)}
        for canonical in (*README_NAMES, *MANIFESTS):
            name = names.get(canonical.casefold())
            if name is None:
                if relative.as_posix() in self.complete_directories:
                    continue
                name = canonical
            file = relative / name
            content = self.read(file)
            if content is None:
                continue
            if canonical in README_NAMES:
                self.read_document(file, content, discover=relative == Path("."))
            else:
                self.read_manifest(file, canonical, content)

    def read_document(self, file: Path, content: str, *, discover: bool):
        source = _cite(file.as_posix())
        prose = []
        commands = []
        fence = ""
        for raw in content.splitlines():
            raw = raw.strip()
            if raw.startswith(("```", "~~~")):
                delimiter = raw[:3]
                fence = "" if fence == delimiter else fence or delimiter
                continue
            line = _display(raw, limit=320)
            if not line or line == "[已隐藏敏感行]":
                continue
            command_candidates = re.findall(r"`([^`]+)`", line) if not fence and "`" in line else [line]
            found = [candidate for candidate in command_candidates if COMMAND.match(candidate)]
            commands.extend(candidate for candidate in found if candidate not in commands)
            if not fence and not found and len(prose) < 3 and not line.startswith(("|", "[!", "<")):
                prose.append(line.lstrip("# ").strip())
            if discover and not fence and len(self.document_paths) < MAX_MODULES * 2:
                for match in DOC_PATH.finditer(line):
                    target = next(part for part in match.groups() if part).split("#", 1)[0].strip().replace("\\", "/")
                    candidate = Path(target)
                    if (candidate.parts and candidate.parts[0].casefold() not in DOCUMENTATION
                            and all(_public_part(part) for part in candidate.parts)):
                        self.document_paths.setdefault(candidate, file.as_posix())
        destination = self.overview if discover else self.modules
        destination.append(f"- {source}" + (f" · {_display(' / '.join(prose), limit=325)}" if prose else ""))
        if len(commands) > 6:
            self.notices.append(f"{source} 的部分命令示例未展开。")
        commands.sort(key=_command_priority)
        self.commands.extend(f"- {source} · `{_display(command)}`" for command in commands[:6])

    def read_manifest(self, file: Path, canonical: str, content: str):
        source = _cite(file.as_posix())
        language = MANIFESTS[canonical]
        self.python |= language.startswith("Python")
        if canonical not in {"package.json", "pyproject.toml"}:
            self.overview.append(f"- {source} · {language}")
            evidence = "`python -m pytest`" if canonical == "pytest.ini" else f"{language} 构建或运行配置。"
            self.commands.append(f"- {source} · {evidence}")
            return
        try:
            manifest = _mapping(json.loads(content) if canonical == "package.json" else tomllib.loads(content))
        except (ValueError, RecursionError):
            self.overview.append(f"- {source} · {language}")
            self.notices.append(f"{source} 格式无法解析。")
            return
        project = _mapping(manifest.get("project")) if canonical == "pyproject.toml" else manifest
        description = [_display(project[key]) for key in ("name", "description") if isinstance(project.get(key), str)]
        self.overview.append(f"- {source} · " + " · ".join((language, *description)))
        if canonical == "pyproject.toml":
            tool = _mapping(manifest.get("tool"))
            for section in ("scripts", "gui-scripts"):
                entries = _mapping(project.get(section))
                for key, value in islice(entries.items(), 8):
                    if isinstance(value, str):
                        self.modules.append(f"- {source} · project.{section}.{_display(key)} → `{_display(value)}`")
                        self.commands.append(f"- {source} · 安装后的命令 `{_display(key)}`。")
            if "ini_options" in _mapping(tool.get("pytest")):
                self.commands.append(f"- {source} · tool.pytest.ini_options（`python -m pytest`）。")
            return
        for key in ("main", "module", "bin"):
            value = project.get(key)
            if isinstance(value, str):
                self.modules.append(f"- {source} · {key} → `{_display(value)}`")
            if key == "bin" and isinstance(value, dict):
                for name, target in islice(value.items(), 6):
                    if isinstance(target, str):
                        self.modules.append(f"- {source} · bin.{_display(name)} → `{_display(target)}`")
        scripts = _mapping(project.get("scripts"))
        ordered = [*filter(scripts.__contains__, SCRIPT_ORDER), *sorted(set(scripts).difference(SCRIPT_ORDER))]
        for key in ordered[:8]:
            if not isinstance(scripts[key], str):
                continue
            if SCRIPT_NAME.fullmatch(key) and _display(key) == key:
                self.commands.append(f"- {source} · scripts.{key}（`npm run {key}`）。")
            else:
                self.commands.append(f"- {source} · 可在 scripts 中查看自定义命令。")
        if len(ordered) > 8:
            self.notices.append(f"{source} 的部分脚本未展开。")

    def collect(self):
        main = Path(".")
        self.read_directory(main)
        module_dirs: dict[Path, str | None] = {}
        for relative, source in self.document_paths.items():
            try:
                info = self.inspect(relative)
            except (ValueError, OSError):
                continue
            if info is None:
                continue
            if stat.S_ISDIR(info.st_mode) or (
                stat.S_ISREG(info.st_mode) and relative.suffix.lower() not in {".md", ".rst", ".txt"}
            ):
                self.modules.append(f"- {_cite(relative.as_posix())} · 来源 {_cite(source)}")
                folder = relative if stat.S_ISDIR(info.st_mode) else relative.parent
                if folder != main:
                    module_dirs.setdefault(folder, source)
        for container in map(Path, MODULE_CONTAINERS):
            for name in self.list_directory(container):
                child = container / name
                if not _public_part(name):
                    continue
                try:
                    info = self.inspect(child)
                except (ValueError, OSError):
                    self.notices.append(f"{_cite(child.as_posix())} 不可读取或已过滤。")
                    self.incomplete_sources = True
                    continue
                if info is not None and stat.S_ISDIR(info.st_mode):
                    module_dirs.setdefault(child, None)
        if len(module_dirs) > MAX_MODULES:
            self.notices.append("模块清单超过扫描上限，其余模块未采集。")
            self.incomplete_sources = True
        modules = list(islice(module_dirs, MAX_MODULES))
        for relative in modules:
            if module_dirs[relative] is None:
                self.modules.append(f"- {_cite(relative.as_posix())} · 模块目录")
            self.read_directory(relative)
        if self.source_limit:
            self.notices.append(f"已达到 {MAX_TEXTS} 份资料上限，其余资料未采集。")
        self.add_entrypoints([main, *modules])

    def add_entrypoints(self, folders: list[Path]):
        python_sources: dict[Path, os.stat_result] = {}
        visited = set()
        for folder in folders:
            for area in (folder, folder / "src", folder / "tests", folder / "test"):
                if area in visited:
                    continue
                visited.add(area)
                names = self.list_directory(area)
                if area.name in {"src", "tests", "test"} and area.as_posix() in self.complete_directories:
                    self.modules.append(f"- {_cite(area.as_posix())} · {'源码' if area.name == 'src' else '测试'}目录")
                if area.name == "src":
                    packages = [area / name for name in names if _public_part(name) and "." not in name]
                    subfolders = packages[:8]
                    if len(packages) > len(subfolders):
                        self.notices.append(f"{_cite(area.as_posix())} 的部分子目录未采集。")
                else:
                    subfolders = []
                candidates = [area / name for name in names if name.endswith(".py") and name != "setup.py"]
                for package in subfolders:
                    candidates.extend(package / name for name in self.list_directory(package) if name.endswith(".py"))
                for relative in candidates:
                    try:
                        info = self.inspect(relative)
                    except (ValueError, OSError):
                        continue
                    if info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                        self.python = True
                        if info.st_size <= MAX_TEXT_BYTES:
                            python_sources.setdefault(self.root / relative, info)
                        else:
                            self.notices.append(f"{_cite(relative.as_posix())} 超过 Python 入口摘要的大小上限。")
        if self.python and not any("Python" in line for line in self.overview):
            self.overview.append("- 检测到 Python 源码。")
        if not python_sources:
            return
        selected = sorted(python_sources, key=lambda path: (path.name not in PYTHON_ENTRY_FILES,
                                                             len(path.parts), path.as_posix()))
        if len(selected) > MAX_PYTHON_FILES:
            self.notices.append("Python 入口摘要仅显示部分文件。")
        try:
            selected_info = {path: python_sources[path] for path in selected[:MAX_PYTHON_FILES]}
            outline = _OverviewRepoMap(self, selected_info).build(max_chars=650)
        except (OSError, ValueError, RuntimeError):
            self.notices.append("Python 入口摘要不可用。")
            return
        if "(definitions unavailable)" in outline or "(source too large" in outline:
            self.notices.append("部分 Python 定义无法读取。")
        self.python_outline = ["Python 入口与定义（相对路径与行号）", *(_display(line) for line in outline.splitlines()[1:])]


def _git_lines(git: GitRead) -> list[str]:
    snapshot = git.snapshot
    if git.state == "not_git":
        return ["- 非 Git 目录，Git 状态不适用。"]
    if snapshot is None:
        return [f"- {_display(git.diagnostic or 'Git 状态不可用。')}"]
    branch = _display(snapshot.branch) if snapshot.branch is not None else "分离头指针"
    lines = [f"- 分支 {branch} · HEAD {snapshot.head or '尚无提交'}"]
    if git.diagnostic:
        lines.append(f"- {_display(git.diagnostic)}")
    if snapshot.truncated:
        lines.append("- Git 状态仅采集到一部分。")
    if not snapshot.paths:
        lines.append("- 当前未获得可显示的改动路径。" if snapshot.truncated or git.diagnostic
                     else "- 扫描范围内的可见路径无未提交改动（工作树干净）。")
        return lines
    staged = sum(index not in {".", "?"} for index, _ in snapshot.paths.values())
    unstaged = sum(worktree not in {".", "?"} for _, worktree in snapshot.paths.values())
    untracked = sum(worktree == "?" for _, worktree in snapshot.paths.values())
    lines.append(f"- 已采集路径 · 已暂存 {staged} · 未暂存 {unstaged} · 未跟踪 {untracked}")
    for path, (index, worktree) in sorted(snapshot.paths.items()):
        statuses = []
        if index not in {".", "?"}:
            statuses.append(f"已暂存 {index}")
        if worktree != ".":
            statuses.append("未跟踪" if worktree == "?" else f"未暂存 {worktree}")
        lines.append(f"- {_cite(path)} · " + "，".join(statuses))
    return lines


class ProjectOverviewReader:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def scan(self, root: Path) -> ProjectOverview:
        try:
            root = self.workspace.resolve(".", root)
            if not root.is_dir():
                raise ValueError("not a directory")
        except (OSError, ValueError, RuntimeError):
            raise ProjectOverviewError("当前工作目录不存在、无法读取或超出工作区。") from None
        scanned_at = datetime.now().astimezone()
        sources = _SourceScan(self.workspace, root)
        sources.collect()
        git = read_git_status(root, self.workspace)
        if (git.state == "unavailable" and sources.observations
                and not (sources.overview or sources.modules or sources.commands or sources.python_outline)):
            raise ProjectOverviewError("项目资料与 Git 状态均未能读取。")
        notices = list(dict.fromkeys(sources.notices))
        overview = sources.overview or ["- 暂未找到可读取的项目说明或已知项目清单。"]
        modules = sources.modules or ["- 暂未找到可识别的模块或入口。"]
        module_budget = 850 if sources.python_outline else 1_450
        module_text = _bounded_lines(list(dict.fromkeys(modules)), module_budget, "- 部分模块和入口已省略。")
        if sources.python_outline:
            module_text += "\n" + _bounded_lines(sources.python_outline, 610, "- 其余 Python 入口与定义已省略。")
        commands = list(dict.fromkeys(sources.commands)) or ["- 暂未在已读取资料中找到运行或验证命令。"]
        commands.sort(key=_command_priority)
        sections = [
            f"扫描时间 {scanned_at.isoformat(timespec='seconds')} · 目录 {_display(str(root), limit=350)}",
            "## 项目总览\n" + _bounded_lines(overview, 850, "- 部分项目资料摘要已省略。"),
            "## 主要模块与入口\n" + module_text,
            "## 运行和验证\n" + _bounded_lines(commands, 1_250, "- 部分运行和验证条目已省略。"),
            "## 当前未提交改动\n" + _bounded_lines(_git_lines(git), 1_350, "- 其余 Git 路径未在终端摘要中展开。"),
        ]
        if notices:
            sections.append(_bounded_lines([f"- {notice}" for notice in notices], 550, "- 其余采集提示已省略。"))
        observations = tuple(sources.observations.values())
        return ProjectOverview(
            root, scanned_at, "\n\n".join(sections), observations, git,
            _complete_directories=sources.complete_directories, _missing_paths=frozenset(sources.missing_paths),
            _incomplete_sources=sources.incomplete_sources or any(item.availability != "read" for item in observations),
        )


def _confirmed_missing(project: ProjectOverview, relative: str) -> bool:
    directory = Path(".")
    for part in Path(relative).parts:
        names = project._complete_directories.get(directory.as_posix())
        if names is not None and os.path.normcase(part) not in names:
            return True
        directory /= part
        if os.path.normcase(directory.as_posix()) in project._missing_paths:
            return True
    return False


def _source_changes(previous: ProjectOverview, current: ProjectOverview) -> list[str]:
    old = {item.path: item for item in previous.observations}
    new = {item.path: item for item in current.observations}
    lines = []
    for path in sorted(old.keys() | new.keys()):
        before, after = old.get(path), new.get(path)
        old_digest, new_digest = before.digest if before else None, after.digest if after else None
        if old_digest and new_digest and old_digest != new_digest:
            message = "资料内容变化"
        elif old_digest and not new_digest:
            message = "资料已移除" if after is None and _confirmed_missing(current, path) else "当前未读取此资料，无法比较"
        elif new_digest and not old_digest:
            message = "新增资料" if _confirmed_missing(previous, path) else "本次新增可比较的资料"
        else:
            continue
        lines.append(f"- {message} · {_cite(path)}")
    if previous._incomplete_sources or current._incomplete_sources:
        lines.insert(0, "- 部分来源读取或扫描受限，资料比较以实际采集内容为准。")
    return lines


def _git_status(status: tuple[str, str], partial: bool) -> tuple[str, str | None]:
    index, worktree = status
    return ("." if index == "?" else index, None if partial and worktree == "." else worktree)


def _git_changes(before: GitRead, after: GitRead) -> list[str]:
    old, new = before.snapshot, after.snapshot
    if old is None or new is None:
        return [] if before.state == after.state == "not_git" else ["- Git 状态无法进行完整比较。"]
    lines = []
    if old.branch != new.branch:
        lines.append(f"- Git 分支变化 · {_display(old.branch or '分离头指针')} → {_display(new.branch or '分离头指针')}")
    if old.head != new.head:
        lines.append(f"- Git HEAD 更新 · {old.head or '尚无提交'} → {new.head or '尚无提交'}")
    partial_before = old.truncated or bool(before.diagnostic)
    partial_after = new.truncated or bool(after.diagnostic)
    if partial_before or partial_after:
        lines.append("- 部分 Git 状态未采集，比较仅包含可确认的状态变化。")
    for path in sorted(old.paths.keys() | new.paths.keys()):
        if path not in old.paths or path not in new.paths:
            if path not in old.paths and not partial_before:
                lines.append(f"- Git 改动列表新增观察项 · {_cite(path)}")
            if path not in new.paths and not partial_after:
                lines.append(f"- Git 改动列表不再报告 · {_cite(path)}")
            continue
        changed = []
        for label, left, right in zip(("已暂存", "未暂存／未跟踪"),
                                      _git_status(old.paths[path], partial_before),
                                      _git_status(new.paths[path], partial_after)):
            if left is not None and right is not None and left != right:
                changed.append(f"{label} {left} → {right}")
        if changed:
            lines.append(f"- Git 改动状态变化 · {_cite(path)} · " + "，".join(changed))
    return lines


def compare_overviews(previous: ProjectOverview, current: ProjectOverview) -> tuple[str, ...]:
    """Compare captured evidence from two scans of the same working directory."""
    if previous.root != current.root:
        return ()
    git_changes = _git_changes(previous.git, current.git)
    source_changes = _source_changes(previous, current)
    if not git_changes and not source_changes:
        return ("比较范围内未观察到变化。",)
    source_text = _bounded_lines(source_changes, 900, "- 其余资料比较结果已省略。")
    git_text = _bounded_lines(git_changes, 2_400 - len(source_text), "- 其余 Git 比较结果已省略。")
    return (*git_text.splitlines(), *source_text.splitlines())
