"""Collect local Git status within the current project scan directory."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Literal

from ..infrastructure.workspace import Workspace
from ..tools.repo_map import SKIP_FILES, _ignore_directory


MAX_STATUS_PATHS = 512
MAX_STATUS_BYTES = 1024 * 1024
MAX_FILTER_DRIVERS = 32
MAX_FILTER_CONFIG_BYTES = 8192
GIT_TIMEOUT = 4
READ_ARGS = ("--no-optional-locks", "-c", "core.fsmonitor=false")
STATUS_ARGS = (
    "status", "--porcelain=v2",
    "--branch", "-z", "--no-renames", "--untracked-files=all", "--ignore-submodules=dirty", "--", ".",
)
FILTER_CONFIG = r"^filter\..*\.(clean|process|required)$"
UNTRACKED = ("?", "?")
GENERATED_DIRECTORIES = {"coverage", "out", "target", "vendor"}
SENSITIVE_NAMES = re.compile(
    r"(?:^|[-_.])(?:credentials?|secrets?|passwords?|private[-_]?keys?)(?:[-_.]|$)", re.IGNORECASE,
)
SENSITIVE_FILES = SKIP_FILES | {"api_key.json", "api-key.json", "token.json", "id_rsa", "id_ed25519"}
SENSITIVE_SUFFIXES = {".key", ".pem", ".pfx", ".p12"}


@dataclass(frozen=True)
class GitSnapshot:
    branch: str | None
    head: str | None
    paths: dict[str, tuple[str, str]]
    truncated: bool = False


@dataclass(frozen=True)
class GitRead:
    state: Literal["ok", "not_git", "unavailable"]
    snapshot: GitSnapshot | None = None
    diagnostic: str | None = None


def _status_records(data: bytes) -> Iterator[bytes]:
    start = 0
    while (end := data.find(b"\0", start)) >= 0:
        yield data[start:end]
        start = end + 1


def _path_status(record: bytes) -> tuple[bytes, tuple[str, str]] | None:
    if record.startswith(b"? "):
        return record[2:], UNTRACKED
    fields_before_path = {b"1": 8, b"u": 10}.get(record[:1])
    if fields_before_path is None:
        return None
    fields = record.split(b" ", fields_before_path)
    if len(fields) != fields_before_path + 1 or not re.fullmatch(rb"[.MADRCUT]{2}", fields[1]):
        return None
    status = fields[1].decode("ascii")
    return fields[-1], (status[0], status[1])


def _parse_git_status(
    data: bytes, prefix: str, path_allowed: Callable[[str], bool], filtered_paths: set[str] | None,
) -> GitSnapshot:
    branch = head = None
    paths: dict[str, tuple[str, str]] = {}
    path_limit_reached = False
    truncated = len(data) > MAX_STATUS_BYTES
    prefix = prefix.rstrip("/") + "/" if prefix else ""
    records = _status_records(data[:MAX_STATUS_BYTES])
    for record in records:
        if record.startswith(b"# branch.head "):
            name = record[len(b"# branch.head "):].decode("utf-8", errors="surrogateescape")
            if name != "(detached)" and name.isprintable():
                branch = name
        elif record.startswith(b"# branch.oid "):
            oid = record[len(b"# branch.oid "):]
            if re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
                head = oid.decode("ascii")
        elif record.startswith(b"2 "):
            next(records, None)  # A rename record includes a second NUL-terminated path.
        else:
            change = _path_status(record)
            if change is None:
                continue
            path, status = change
            name = path.decode("utf-8", errors="surrogateescape")
            if not name.startswith(prefix):
                continue
            relative = name[len(prefix):]
            if not relative.isprintable():
                truncated = True
                continue
            if filtered_paths is None or relative in filtered_paths:
                if status[0] in {".", "?"}:
                    continue
                status = (status[0], ".")
            previous = paths.get(relative)
            if previous is None:
                if path_limit_reached or not path_allowed(relative):
                    continue
                if len(paths) == MAX_STATUS_PATHS:
                    path_limit_reached = True
                    continue
            elif status == UNTRACKED:
                status = (previous[0], "?")  # A staged deletion can leave an untracked copy on disk.
            elif previous == UNTRACKED:
                status = (status[0], "?")
            paths[relative] = status
    return GitSnapshot(branch, head, paths, path_limit_reached or truncated)


def parse_git_status(data: bytes, prefix: str) -> GitSnapshot:
    """Decode porcelain v2 records and rebase paths to the scan directory."""
    return _parse_git_status(data, prefix, lambda _: True, set())


def _allowed_path(name: str, root: Path, workspace: Workspace) -> bool:
    relative = Path(name)
    if relative.anchor or not relative.parts or any(part == ".." or Path(part).anchor for part in relative.parts):
        return False
    if any(_ignore_directory(part) or part.casefold() in GENERATED_DIRECTORIES
           or SENSITIVE_NAMES.search(part) for part in relative.parts):
        return False
    if relative.name.casefold() in SENSITIVE_FILES or relative.suffix.casefold() in SENSITIVE_SUFFIXES:
        return False
    if workspace.is_excluded(root / relative):
        return False
    target = root
    for part in relative.parts:
        target /= part
        try:
            info = target.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return True  # Status can report a deleted directory or file.
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    return True


def _run_git(
    root: Path, env: dict[str, str], *args: str, data: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *READ_ARGS, *args], cwd=root, env=env,
        stdin=subprocess.DEVNULL if data is None else None, input=data,
        capture_output=True, timeout=GIT_TIMEOUT, check=False,
    )


def _scan_prefix(output: bytes, root: Path) -> str | None:
    lines = output.removesuffix(b"\n").split(b"\n")
    if len(lines) != 2 or not lines[0]:
        return None
    top = Path(os.fsdecode(lines[0]))
    if not top.is_absolute():
        return None
    top = top.resolve()
    if not root.is_relative_to(top):
        return None
    prefix = lines[1].decode("utf-8", errors="surrogateescape")
    expected = "" if root == top else root.relative_to(top).as_posix() + "/"
    return prefix if prefix == expected else None


def _disable_filters(root: Path, env: dict[str, str]) -> set[bytes] | None:
    config = _run_git(root, env, "config", "--includes", "--null", "--name-only", "--get-regexp", FILTER_CONFIG)
    if config.returncode == 1 and not config.stdout and not config.stderr:
        return set()
    if config.returncode != 0 or len(config.stdout) > MAX_FILTER_CONFIG_BYTES or not config.stdout.endswith(b"\0"):
        return None
    drivers = {key[len(b"filter."):].rsplit(b".", 1)[0] for key in _status_records(config.stdout)}
    if len(drivers) > MAX_FILTER_DRIVERS:
        return None
    overrides = []
    for driver in sorted(drivers):
        name = driver.decode("utf-8", errors="surrogateescape")
        if not name or not name.isprintable():
            return None
        overrides.extend((f"filter.{name}.{field}", value) for field, value in (
            ("clean", ""), ("process", ""), ("required", "false"),
        ))
    for index, (key, value) in enumerate(overrides):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    env["GIT_CONFIG_COUNT"] = str(len(overrides))
    return drivers


def _paths_with_filters(root: Path, env: dict[str, str], drivers: set[bytes]) -> set[str] | None:
    if not drivers:
        return set()
    tracked = _run_git(root, env, "ls-files", "--cached", "-z", "--", ".")
    if tracked.returncode != 0 or len(tracked.stdout) > MAX_STATUS_BYTES:
        return None
    if not tracked.stdout:
        return set()
    attrs = _run_git(root, env, "check-attr", "-z", "--stdin", "filter", data=tracked.stdout)
    if attrs.returncode != 0 or len(attrs.stdout) > MAX_STATUS_BYTES or not attrs.stdout.endswith(b"\0"):
        return None
    records = attrs.stdout[:-1].split(b"\0")
    if len(records) != 3 * tracked.stdout.count(b"\0"):
        return None
    return {path.decode("utf-8", errors="surrogateescape")
            for path, _, attribute in zip(records[::3], records[1::3], records[2::3]) if attribute in drivers}


def read_git_status(root: Path, workspace: Workspace) -> GitRead:
    """Read branch, HEAD, and staged, unstaged and untracked paths with fixed Git commands."""
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    env.update(LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1")
    unavailable = GitRead("unavailable", diagnostic="Git 状态不可用。")
    try:
        root = workspace.resolve(".", root)
        if not root.is_dir():
            return unavailable
        scope = _run_git(root, env, "rev-parse", "--show-toplevel", "--show-prefix")
        if scope.returncode != 0:
            if scope.stderr.startswith(b"fatal: not a git repository"):
                return GitRead("not_git")
            return unavailable
        prefix = _scan_prefix(scope.stdout, root)
        if prefix is None:
            return unavailable
        drivers = _disable_filters(root, env)
        if drivers is None:
            return unavailable
        filtered = _paths_with_filters(root, env, drivers)
        status = _run_git(root, env, *STATUS_ARGS)
    except FileNotFoundError:
        if any(os.path.lexists(directory / ".git") for directory in (root, *root.parents)):
            return GitRead("unavailable", diagnostic="找不到 Git，无法读取状态。")
        return GitRead("not_git")
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return unavailable
    if status.returncode != 0:
        return unavailable
    snapshot = _parse_git_status(
        status.stdout, prefix, lambda name: _allowed_path(name, root, workspace), filtered,
    )
    if filtered is None or any(_allowed_path(name, root, workspace) for name in filtered):
        diagnostic = "受 Git 内容筛选器影响，部分工作树状态无法确认。"
        return GitRead("ok", replace(snapshot, truncated=True), diagnostic)
    if status.stderr:
        return GitRead("ok", replace(snapshot, truncated=True), "Git 返回了警告，部分改动路径可能未采集。")
    return GitRead("ok", snapshot)
