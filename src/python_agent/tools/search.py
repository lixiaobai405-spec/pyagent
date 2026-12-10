"""Bounded, read-only literal text search in the tool working directory."""

from fnmatch import fnmatchcase
import os
from pathlib import Path
import re
import stat
from typing import Callable

from .base import Tool, object_schema
from .source_paths import git_files, is_link


DEFAULT_LIMIT = 50
MAX_CANDIDATES = 4_096
MAX_FILE_BYTES = 1024 * 1024
MAX_READ_BYTES = 32 * MAX_FILE_BYTES
MAX_OUTPUT_CHARS = 12_000
TRUNCATED = "... (search scope or output limited; narrow path, include, or query)"
_SKIP_DIRECTORIES = {
    ".git", ".hg", ".svn", ".pyagent", ".memory", ".runtime", ".task_outputs", ".transcripts",
    ".venv", "venv", "__pycache__", "node_modules", "target", "build", "dist", ".ssh", ".aws",
}
_SECRET_STEMS = {"secret", "secrets", "credential", "credentials", "private_key", "private_keys",
                 "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
_KEY_EXTENSIONS = {".key", ".pem", ".pfx", ".p12", ".jks"}


_RELATIVE_PATH = (
    r"^(?![/\\]|[A-Za-z]:)"  # Rooted and drive-qualified paths.
    r"(?!(?:.*[/\\])?\.\.(?:[/\\]|$))"  # Parent directory components.
    r"[^\x00\r\n]+(?![\s\S])"
)
_SEARCH_PATH = r"^(?![A-Za-z]:(?![/\\]))[^\x00\r\n]+(?![\s\S])"


def search_text_tool(search: Callable) -> Tool:
    return Tool(
        "search_text", "Find literal text in an explicitly selected file or directory.",
        object_schema({
            "query": {"type": "string", "pattern": r"^[^\r\n]+(?![\s\S])",
                      "description": "Non-empty single-line text to find."},
            "path": {"type": "string", "pattern": _SEARCH_PATH,
                     "description": "Relative or absolute file or directory path, default '.'."},
            "include": {"type": "string", "minLength": 1, "description": "Optional filename glob."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200,
                      "description": f"Maximum matches to return, default {DEFAULT_LIMIT}."},
        }, ["query"]),
        search, strict_input=True,
    )


def _excluded_name(name):
    normalized = name.casefold()
    return (normalized in _SKIP_DIRECTORIES
            or (normalized.startswith((".env.", ".env-")) and normalized != ".env.example")
            or normalized in {".env", ".netrc", ".npmrc", ".pypirc", ".git-credentials"}
            or Path(normalized).stem in _SECRET_STEMS
            or Path(normalized).suffix in _KEY_EXTENSIONS
            or (os.name == "nt" and (":" in name or name.endswith((".", " ")))))


def _excerpt(line, position):
    if len(line) <= 300:
        return line.strip()
    start = max(position - 60, 0)
    return ("…" if start else "") + line[start:start + 300].strip() + ("…" if start + 300 < len(line) else "")


class TextSearch:
    def __init__(self, workspace, cwd=None, *, full_access=None):
        self.workspace = workspace
        self.cwd = cwd or (lambda: workspace.root)
        self.full_access = full_access or (lambda: False)

    def _mode(self, path, base, full_access):
        """Check each component before following paths or opening files."""
        if path == base:
            return base.stat().st_mode
        relative = path.relative_to(base)
        current = base
        for name in relative.parts:
            current = current / name
            if _excluded_name(name) or (not full_access and self.workspace.is_excluded(current)):
                return None
            try:
                info = current.lstat()
            except FileNotFoundError:
                return None
            if is_link(current, info):
                return None
        if path.resolve() != path:
            return None
        return info.st_mode

    def _candidates(self, scope, base, directory, full_access):
        if not directory:
            listed = git_files(scope.parent, scope.name, literal=True)
            if listed is None or scope.name in listed:
                yield scope
            return
        listed = git_files(scope)
        if listed is not None:
            for name in listed:
                if re.fullmatch(_RELATIVE_PATH, name):
                    yield scope / name
            return
        pending = [scope]
        while pending:
            folder = pending.pop()
            with os.scandir(folder) as entries:
                for entry in entries:
                    candidate = Path(entry.path)
                    yield candidate
                    if entry.is_dir(follow_symlinks=False):
                        mode = self._mode(candidate, base, full_access)
                        if mode is not None and stat.S_ISDIR(mode):
                            pending.append(candidate)

    def search(self, query, path=".", include=None, limit=DEFAULT_LIMIT):
        full_access = self.full_access()
        base = self.workspace.resolve(".", self.cwd(), include_agent_home=full_access)
        if not re.fullmatch(_SEARCH_PATH, path):
            raise ValueError("path must be a file or directory")
        scope = Path(os.path.abspath(base / path))
        resolved = self.workspace.resolve(str(scope), base, allow_outside=True, include_agent_home=full_access)
        external = not scope.is_relative_to(base)
        if external:
            if resolved != scope or any(_excluded_name(part) for part in scope.parts[1:]):
                raise ValueError("path must be an accessible regular file or directory")
            base = scope if scope.is_dir() else scope.parent
        mode = self._mode(scope, base, full_access)
        if mode is None or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise ValueError("path must be an accessible regular file or directory")

        results = []
        remaining = MAX_READ_BYTES
        output_left = MAX_OUTPUT_CHARS - len(TRUNCATED) - 1
        limited = False
        try:
            for number, candidate in enumerate(self._candidates(scope, base, stat.S_ISDIR(mode), full_access), 1):
                if number > MAX_CANDIDATES or remaining <= 0:
                    limited = True
                    break
                if include is not None and not fnmatchcase(candidate.name, include):
                    continue
                mode = self._mode(candidate, base, full_access)
                if mode is None or not stat.S_ISREG(mode):
                    continue
                read_limit = min(MAX_FILE_BYTES + 1, remaining)
                with candidate.open("rb") as handle:
                    data = handle.read(read_limit)
                remaining -= len(data)
                if len(data) > MAX_FILE_BYTES or (len(data) == read_limit and not remaining):
                    limited = True
                    continue
                if b"\0" in data:
                    continue
                try:
                    lines = data.decode("utf-8-sig").splitlines()
                except UnicodeDecodeError:
                    continue
                location = candidate.as_posix() if external else candidate.relative_to(base).as_posix()
                for line_number, line in enumerate(lines, 1):
                    position = line.find(query)
                    if position < 0:
                        continue
                    hit = f"{location}:{line_number}:{_excerpt(line, position)}"
                    if len(results) >= limit or len(hit) >= output_left:
                        return "\n".join([*results, TRUNCATED])
                    results.append(hit)
                    output_left -= len(hit) + 1
        except OSError:
            limited = True
        if limited:
            results.append(TRUNCATED)
        return "\n".join(results) if results else "(no matches)"

    def tool(self):
        return search_text_tool(self.search)
