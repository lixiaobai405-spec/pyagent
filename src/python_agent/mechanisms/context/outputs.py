"""大工具结果与原始对话归档；模型通过指针按需取回。"""

import json
from pathlib import Path
import re
import time


class ToolOutputStore:
    def __init__(self, root):
        self.root = root

    def persisted_path(self, output):
        candidate = None
        if output.startswith("<persisted-output>\n"):
            candidate = next((line.removeprefix("Full output: ") for line in output.splitlines() if line.startswith("Full output: ")), None)
        prefix = "[Earlier tool result saved at "
        if output.startswith(prefix) and output.endswith("]"):
            candidate = output.removeprefix(prefix).removesuffix("]")
        if candidate:
            path = Path(candidate)
            if path.resolve().is_relative_to(self.root.resolve()) and path.is_file():
                return path
        return None

    def save(self, ident, output):
        self.root.mkdir(parents=True, exist_ok=True)
        filename = (re.sub(r"[^A-Za-z0-9._-]", "_", str(ident))[:120] or "unknown") + ".txt"
        path = self.root / filename
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("Tool output path escapes store")
        path.write_text(output, encoding="utf-8")
        return path

    def preview(self, ident, output, preview_chars=2000):
        path = self.persisted_path(output)
        if path:
            with path.open(encoding="utf-8") as handle:
                preview = handle.read(preview_chars)
        else:
            path, preview = self.save(ident, output), output[:preview_chars]
        return f"<persisted-output>\nFull output: {path}\nPreview:\n{preview}\n</persisted-output>"

    def persist_large(self, ident, output, threshold=30000):
        return self.preview(ident, output) if len(output) > threshold else output


class TranscriptStore:
    def __init__(self, root):
        self.root = root

    def write(self, messages):
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"transcript_{time.time_ns()}.jsonl"
        with path.open("x", encoding="utf-8") as handle:
            for message in messages:
                handle.write(json.dumps(message, ensure_ascii=False) + "\n")
        return path

    def is_archive(self, message):
        content = message.get("content")
        match = re.fullmatch(r"\[\d+ messages archived at (.+)\]", content) if isinstance(content, str) else None
        return bool(match and Path(match[1]).is_file() and Path(match[1]).resolve().is_relative_to(self.root.resolve()))
