"""Build a bounded Python source outline using local files and the standard library."""

import ast
from collections import deque
import os
from pathlib import Path
import re
import stat

from .base import Tool, object_schema
from .source_paths import git_files, is_link


DEFAULT_MAX_CHARS = 6_000
MAX_CHARS = 12_000
MIN_CHARS = 256
MAX_SOURCE_BYTES = 256 * 1024
MAX_FILES = 256
MAX_DEFINITIONS = 30
TRUNCATED = "... (map limited; use repo_map(path=...) to narrow the directory)"
SKIP_DIRECTORIES = {"venv", "env", "virtualenv", "__pycache__", "site-packages",
                    "node_modules", "build", "dist"}
SKIP_FILES = {"secret.py", "secrets.py", "credentials.py", "credential.py", "private_keys.py"}
SENSITIVE_DESCRIPTION = re.compile(
    r"(?i)(?:\b(?:password|passwd|secret|token|api[-_ ]?key)\s*[:=]|"
    r"\bbearer\s+\S+|\b(?:sk-[\w-]{12,}|gh[pousr]_[\w-]{12,}|tvly-[\w-]+)|"
    r"BEGIN [A-Z ]*PRIVATE KEY|://[^\s/@]+:[^\s/@]+@)"
)
DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _ignore_directory(name):
    return name.startswith(".") or name.casefold() in SKIP_DIRECTORIES


def _walk_files(directory, workspace):
    pending = deque([directory])
    while pending:
        folder = pending.popleft()
        try:
            children = sorted(folder.iterdir())
        except OSError:
            continue
        for child in children:
            if workspace.is_excluded(child) or is_link(child):
                continue
            if child.is_dir():
                if not _ignore_directory(child.name):
                    pending.append(child)
            elif child.suffix == ".py":
                yield child.relative_to(directory).as_posix()


def _description(node):
    doc = ast.get_docstring(node)
    if not doc:
        return ""
    first_line = " ".join(doc.splitlines()[0].split())
    if SENSITIVE_DESCRIPTION.search(first_line):
        return ""
    return first_line if len(first_line) <= 100 else first_line[:99] + "…"


def _definitions(body, parent=""):
    for node in body:
        if not isinstance(node, DEFINITIONS):
            continue
        name = f"{parent}.{node.name}" if parent else node.name
        kind = "class" if isinstance(node, ast.ClassDef) else "def"
        if isinstance(node, ast.AsyncFunctionDef):
            kind = "async def"
        doc = _description(node)
        yield f"  L{node.lineno} {kind} {name}" + (f" — {doc}" if doc else "")
        if isinstance(node, ast.ClassDef):
            yield from _definitions(node.body, name)


def _outline(file, relative, read_source):
    yield relative
    try:
        source = read_source(file)
        if source is None or len(source) > MAX_SOURCE_BYTES:
            yield "  (source too large to parse)"
            return
        module = ast.parse(source, filename=relative)
    except (OSError, SyntaxError, ValueError, RecursionError):
        yield "  (definitions unavailable)"
        return
    doc = _description(module)
    if doc:
        yield f"  {doc}"
    for number, definition in enumerate(_definitions(module.body), start=1):
        if number > MAX_DEFINITIONS:
            yield "  ... (more definitions in this file)"
            break
        yield definition


class RepoMap:
    def __init__(self, workspace, cwd=None):
        self.workspace = workspace
        self.cwd = cwd or (lambda: workspace.root)

    def _sources(self, directory):
        listed = git_files(directory, "*.py")
        names = _walk_files(directory, self.workspace) if listed is None else listed
        for name in names:
            relative = Path(name)
            if (relative.anchor or ".." in relative.parts or any(_ignore_directory(part) for part in relative.parts[:-1])
                    or not relative.as_posix().isprintable() or relative.suffix != ".py"
                    or relative.name.startswith(".") or relative.name.casefold() in SKIP_FILES):
                continue
            file = directory / relative
            try:
                if (self.workspace.is_excluded(file) or file.resolve(strict=True) != file
                        or is_link(file) or not stat.S_ISREG(file.stat().st_mode)):
                    continue
            except (OSError, RuntimeError):
                continue
            yield file

    def _read_source(self, file):
        with file.open("rb") as handle:
            return handle.read(MAX_SOURCE_BYTES + 1)

    def build(self, path=".", max_chars=DEFAULT_MAX_CHARS):
        if not isinstance(path, str) or not path or Path(path).anchor or not path.isprintable():
            raise ValueError("path must be a relative directory inside the working directory")
        if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not MIN_CHARS <= max_chars <= MAX_CHARS:
            raise ValueError(f"max_chars must be an integer from {MIN_CHARS} to {MAX_CHARS}")
        base = self.workspace.resolve(".", self.cwd())
        directory = self.workspace.resolve(path, base)
        area = directory.relative_to(base)
        if any(_ignore_directory(part) for part in area.parts) or not directory.is_dir():
            raise ValueError("path must be a visible directory inside the working directory")
        original = base
        for part in Path(path).parts:
            original = original / part
            if is_link(original):
                raise ValueError("repo_map does not follow directory links")

        lines = [f"Repo map (Python): {area.as_posix()}"]
        size = len(lines[0])
        if size + 1 + len(TRUNCATED) > max_chars:
            return TRUNCATED
        for number, file in enumerate(self._sources(directory), start=1):
            if number > MAX_FILES:
                return "\n".join([*lines, TRUNCATED])
            for line in _outline(file, file.relative_to(base).as_posix(), self._read_source):
                if size + len(line) + len(TRUNCATED) + 2 > max_chars:
                    return "\n".join([*lines, TRUNCATED])
                lines.append(line)
                size += len(line) + 1
        if len(lines) == 1:
            lines.append("(no Python source files)")
        return "\n".join(lines)

    def tool(self):
        return Tool("repo_map", "Read-only Python code map with paths, definitions, and line numbers. "
                    "If the output is limited, narrow path and then use read_file for details.",
                    object_schema({
                        "path": {"type": "string", "description": "Relative directory; defaults to the working directory."},
                        "max_chars": {"type": "integer", "minimum": MIN_CHARS, "maximum": MAX_CHARS,
                                      "description": f"Output character budget; defaults to {DEFAULT_MAX_CHARS}."},
                    }), self.build)
