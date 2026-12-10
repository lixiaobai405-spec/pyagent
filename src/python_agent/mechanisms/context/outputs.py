"""大工具结果与原始对话归档；模型通过指针按需取回。"""

import json
from collections import deque
from pathlib import Path
import re
import time
from uuid import uuid4

from ...infrastructure.agent_home import checked_path


ARTIFACT_ID = re.compile(r"(tool-result|transcript):([a-f0-9]{32})")
ARTIFACT_LAYOUT = {"tool-result": ("tool-results", ".txt"), "transcript": ("transcripts", ".jsonl")}
MAX_ARTIFACT_CHARS = 12000


class WorkspaceArtifacts:
    def __init__(self, storage):
        self.storage = storage

    def path(self, reference, *, kind=None):
        match = ARTIFACT_ID.fullmatch(reference) if isinstance(reference, str) else None
        if match is None or (kind is not None and kind != match[1]):
            raise ValueError("工作区产物 ID 格式无效。")
        directory, suffix = ARTIFACT_LAYOUT[match[1]]
        root = self.storage.read_dir(directory)
        if root is not None:
            path = checked_path(root / f"{match[2]}{suffix}")
            if path.is_file():
                return path
        raise ValueError("当前工作区中找不到该产物。")

    def write(self, kind, chunks):
        directory, suffix = ARTIFACT_LAYOUT[kind]
        root = self.storage.write_dir(directory)
        ident = uuid4().hex
        path = checked_path(root / f"{ident}{suffix}")
        handle = path.open("x", encoding="utf-8", newline="")
        try:
            with handle:
                handle.writelines(chunks)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return f"{kind}:{ident}"

    def read(self, reference, offset=0, limit=None):
        if type(offset) is not int or offset < 0:
            raise ValueError("offset 必须是非负整数。")
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit 必须是正整数。")
        with self.path(reference).open(encoding="utf-8", newline="") as handle:
            while offset > 0:
                skipped = handle.read(min(offset, MAX_ARTIFACT_CHARS))
                if not skipped:
                    return ""
                offset -= len(skipped)
            return handle.read(limit)

    def _chunks(self, reference):
        with self.path(reference).open(encoding="utf-8", newline="") as handle:
            yield from iter(lambda: handle.read(MAX_ARTIFACT_CHARS), "")

    def read_range(self, reference, offset=0, limit=None, *, tail=None):
        parts = deque()
        total = stored = 0
        for chunk in self._chunks(reference):
            start, total = total, total + len(chunk)
            if tail is not None:
                parts.append(chunk)
                stored += len(chunk)
                while parts and stored - len(parts[0]) >= tail:
                    stored -= len(parts.popleft())
            elif total > offset and (limit is None or start < offset + limit):
                upper = len(chunk) if limit is None else min(len(chunk), offset + limit - start)
                parts.append(chunk[max(0, offset - start):upper])
        selected = "".join(parts)
        if tail is not None:
            selected = selected[-tail:]
            offset = total - len(selected)
        start = min(offset, total)
        end = start + len(selected)
        return selected, {"reference": reference, "start": start, "end": end, "total_chars": total,
                          "next_offset": end if end < total else None}

    def search(self, reference, query, offset=0, max_matches=20):
        if not isinstance(query, str) or not 1 <= len(query) <= 1000:
            raise ValueError("query must be a string of 1 to 1000 characters")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if type(max_matches) is not int or not 1 <= max_matches <= 100:
            raise ValueError("max_matches must be between 1 and 100")
        matches = []
        total = 0
        previous = ""
        cursor = offset
        for chunk in self._chunks(reference):
            if len(matches) <= max_matches:
                window = previous + chunk
                base = total - len(previous)
                while len(matches) <= max_matches:
                    match = window.find(query, max(0, cursor - base))
                    if match < 0:
                        break
                    start = base + match
                    cursor = start + len(query)
                    preview = window[max(0, match - 70):match + len(query) + 70]
                    matches.append({"start": start, "end": cursor, "preview": preview})
                previous = window[-(len(query) - 1):] if len(query) > 1 else ""
            total += len(chunk)
        next_offset = matches[max_matches - 1]["end"] if len(matches) > max_matches else None
        return {"reference": reference, "query": query, "total_chars": total,
                "matches": matches[:max_matches], "next_offset": next_offset}


class ToolOutputStore:
    def __init__(self, root, *, artifacts=None):
        self.root = root
        self.artifacts = artifacts

    def persisted_reference(self, output):
        candidate = None
        if output.startswith("<persisted-output>\n"):
            _, _, header = output.partition("\n")
            line, _, _ = header.partition("\n")
            if line.startswith("Full output: "):
                candidate = line.removeprefix("Full output: ")
        prefix = "[Earlier tool result saved at "
        if output.startswith(prefix) and output.endswith("]"):
            candidate = output.removeprefix(prefix).removesuffix("]")
        if candidate:
            if self.artifacts:
                try:
                    self.artifacts.path(candidate, kind="tool-result")
                except ValueError:
                    return None
                return candidate
            path = Path(candidate)
            if path.resolve().is_relative_to(self.root.resolve()) and path.is_file():
                return path
        return None

    def persisted_path(self, output):
        reference = self.persisted_reference(output)
        if reference is not None and self.artifacts:
            return self.artifacts.path(reference, kind="tool-result")
        return reference

    def save(self, ident, output):
        if self.artifacts:
            return self.artifacts.write("tool-result", (output,))
        self.root.mkdir(parents=True, exist_ok=True)
        filename = (re.sub(r"[^A-Za-z0-9._-]", "_", str(ident))[:120] or "unknown") + ".txt"
        path = self.root / filename
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("Tool output path escapes store")
        path.write_text(output, encoding="utf-8")
        return path

    def preview(self, ident, output, preview_chars=2000):
        reference = self.persisted_reference(output)
        if self.artifacts:
            preview_chars = min(max(0, preview_chars), MAX_ARTIFACT_CHARS)
        if reference and self.artifacts:
            preview = self.artifacts.read(reference, limit=preview_chars) if preview_chars else ""
        elif reference:
            with reference.open(encoding="utf-8") as handle:
                preview = handle.read(preview_chars)
        else:
            reference, preview = self.save(ident, output), output[:preview_chars]
        return f"<persisted-output>\nFull output: {reference}\nPreview:\n{preview}\n</persisted-output>"

    def persist_large(self, ident, output, threshold=30000):
        return self.preview(ident, output) if len(output) > threshold else output


class TranscriptStore:
    def __init__(self, root, *, artifacts=None):
        self.root = root
        self.artifacts = artifacts

    def write(self, messages):
        lines = (json.dumps(message, ensure_ascii=False) + "\n" for message in messages)
        if self.artifacts:
            return self.artifacts.write("transcript", lines)
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"transcript_{time.time_ns()}.jsonl"
        with path.open("x", encoding="utf-8") as handle:
            handle.writelines(lines)
        return path

    def is_archive(self, message):
        content = message.get("content")
        match = re.fullmatch(r"\[\d+ messages archived at (.+)\]", content) if isinstance(content, str) else None
        if match and self.artifacts:
            try:
                self.artifacts.path(match[1], kind="transcript")
            except ValueError:
                return False
            return True
        return bool(match and Path(match[1]).is_file() and Path(match[1]).resolve().is_relative_to(self.root.resolve()))
