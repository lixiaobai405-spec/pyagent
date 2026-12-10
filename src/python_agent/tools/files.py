"""基础文件工具，包含 schema 和实现；工作目录可由任务分配动态提供。"""

import glob
import os
from pathlib import Path

from .base import Tool, object_schema


def _pruned_glob(pattern, base, resolve_path):
    """Use glob's segment matching while filtering directories before enumeration."""
    def resolve(path):
        try:
            return resolve_path(path or ".")
        except (ValueError, OSError, RuntimeError):
            return None

    def descendants(parent, directory, ancestors):
        for name in glob.iglob("*", root_dir=directory):
            match = os.path.join(parent, name)
            target = resolve(match)
            if target is None:
                continue
            yield match, target
            if target.is_dir() and target not in ancestors:
                yield from descendants(match, target, ancestors | {target})

    def matches(path, directories_only=False):
        dirname, segment = os.path.split(path)
        if dirname != path and any(mark in dirname for mark in "*?["):
            parents = matches(dirname, directories_only=True)
        else:
            parents = (dirname,)
        for parent in parents:
            directory = resolve(parent)
            if directory is None or not directory.is_dir():
                continue
            if not segment or segment == "**":
                yield os.path.join(parent, "")
            if segment == "**":
                for match, target in descendants(parent, directory, {directory}):
                    if not directories_only or target.is_dir():
                        yield match
            elif segment:
                for name in glob.iglob(segment, root_dir=directory):
                    match = os.path.join(parent, name)
                    target = resolve(match)
                    if target is not None and (not directories_only or target.is_dir()):
                        yield match

    if any(mark in pattern for mark in "*?["):
        yield from (match for match in matches(pattern) if match)
    elif resolve(pattern) is not None:
        yield from glob.iglob(pattern, root_dir=base)


class FileTools:
    def __init__(self, workspace, cwd=None, *, full_access=None):
        self.workspace = workspace
        self.cwd = cwd or (lambda: workspace.root)
        self.full_access = full_access or (lambda: False)

    def _write_path(self, path):
        full_access = self.full_access()
        return self.workspace.resolve(path, self.cwd(), allow_outside=full_access,
                                      include_agent_home=full_access)

    def read(self, path, limit=None, offset=0):
        target = self.workspace.resolve(path, self.cwd(), allow_outside=True,
                                        include_agent_home=self.full_access())
        with target.open(encoding="utf-8", newline="") as handle:
            text = handle.read()
        if not offset and limit is None:
            return text
        lines = text.splitlines()
        lines = lines[max(0, int(offset or 0)):]
        if limit is not None and int(limit) < len(lines):
            count = int(limit)
            lines = lines[:count] + [f"... ({len(lines) - count} more lines)"]
        return "\n".join(lines)

    def write(self, path, content):
        target = self._write_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="" if "\r\n" in content else None)
        return f"Wrote {len(content)} bytes to {path}"

    def edit(self, path, old_text, new_text):
        target = self._write_path(path)
        text = target.read_text(encoding="utf-8")
        old_text = old_text.replace("\r\n", "\n")
        new_text = new_text.replace("\r\n", "\n")
        if old_text not in text:
            return f"Error: text not found in {path}"
        target.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}"

    def glob(self, pattern):
        base = self.cwd().resolve()
        full_access = self.full_access()
        self.workspace.resolve(".", base, include_agent_home=full_access)
        explicit = Path(pattern).is_absolute() or ".." in Path(pattern).parts

        def resolve(path):
            return self.workspace.resolve(path, base, allow_outside=full_access or explicit,
                                          include_agent_home=full_access)

        if self.workspace.excluded_root is not None or explicit:
            candidates = _pruned_glob(pattern, base, resolve)
        else:
            candidates = glob.iglob(pattern, root_dir=base, recursive=True)
        visible = set()
        for match in candidates:
            try:
                resolve(match)
            except (ValueError, OSError, RuntimeError):
                continue
            visible.add(match)
        matches = sorted(visible)
        shown = matches[:200]
        if len(matches) > 200:
            shown.append("... (more matches omitted; narrow the pattern)")
        return "\n".join(shown) if shown else "(no matches)"

    def tools(self):
        string = {"type": "string"}
        file_path = {"type": "string", "description": "Relative to the tool working directory or an absolute path."}
        return [
            Tool("read_file", "Read a UTF-8 file, including an explicitly selected external file.",
                 object_schema({"path": file_path, "limit": {"type": "integer"}, "offset": {"type": "integer"}},
                               ["path"]), self.read),
            Tool("write_file", "Write UTF-8 content. External writes require full-access.",
                 object_schema({"path": file_path, "content": string}, ["path", "content"]), self.write),
            Tool("edit_file", "Replace exact text once. External edits require full-access.",
                 object_schema({"path": file_path, "old_text": string, "new_text": string},
                               ["path", "old_text", "new_text"]), self.edit),
            Tool("glob", "Find files by relative or absolute pattern; ** matches recursively.", object_schema({"pattern": string}, ["pattern"]), self.glob),
        ]
