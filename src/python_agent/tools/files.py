"""基础文件工具，包含 schema 和实现；工作目录可由任务分配动态提供。"""

import glob
from .base import Tool, object_schema


class FileTools:
    def __init__(self, workspace, cwd=None):
        self.workspace = workspace
        self.cwd = cwd or (lambda: workspace.root)

    def read(self, path, limit=None, offset=0):
        lines = self.workspace.resolve(path, self.cwd()).read_text(encoding="utf-8").splitlines()
        lines = lines[max(0, int(offset or 0)):]
        if limit is not None and int(limit) < len(lines):
            count = int(limit)
            lines = lines[:count] + [f"... ({len(lines) - count} more lines)"]
        return "\n".join(lines)

    def write(self, path, content):
        target = self.workspace.resolve(path, self.cwd())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} bytes to {path}"

    def edit(self, path, old_text, new_text):
        target = self.workspace.resolve(path, self.cwd())
        text = target.read_text(encoding="utf-8")
        if old_text not in text:
            return f"Error: text not found in {path}"
        target.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}"

    def glob(self, pattern):
        base = self.cwd().resolve()
        self.workspace.resolve(".", base)
        matches = sorted({match for match in glob.glob(pattern, root_dir=base, recursive=True)
                          if (base / match).resolve().is_relative_to(base)})
        shown = matches[:200]
        if len(matches) > 200:
            shown.append("... (more matches omitted; narrow the pattern)")
        return "\n".join(shown) if shown else "(no matches)"

    def tools(self):
        string = {"type": "string"}
        return [
            Tool("read_file", "Read a UTF-8 file.", object_schema({"path": string, "limit": {"type": "integer"}, "offset": {"type": "integer"}}, ["path"]), self.read),
            Tool("write_file", "Write UTF-8 content.", object_schema({"path": string, "content": string}, ["path", "content"]), self.write),
            Tool("edit_file", "Replace exact text once.", object_schema({"path": string, "old_text": string, "new_text": string}, ["path", "old_text", "new_text"]), self.edit),
            Tool("glob", "Find files; ** matches recursively.", object_schema({"pattern": string}, ["pattern"]), self.glob),
        ]
