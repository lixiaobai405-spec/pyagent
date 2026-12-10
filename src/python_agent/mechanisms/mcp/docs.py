"""List and search a bounded local directory of read-only Markdown files."""

import json
from pathlib import Path
import os
import re
import stat


MAX_FILE_BYTES = 256 * 1024
MAX_FILES = 256
MAX_DIRECTORIES = 256
MAX_RESULT_CHARS = 8192
DOC_RESULT_KEYS = {"search_docs": "matches", "list_docs": "files"}
PRIVATE_FILE = re.compile(r"(?i)(?:^|[-_.])(?:secrets?|credentials?|passwords?|tokens?|private[-_]?keys?)(?:[-_.]|$)")


def is_public_doc_name(name):
    return not name.startswith(".") and name.isprintable() and not PRIVATE_FILE.search(name)


def normalize_docs_directory(directory):
    if isinstance(directory, str) and directory and directory.isprintable():
        path = Path(directory.replace("\\", "/"))
        if (not path.anchor and not any(character in directory for character in '<>:"|?*')
                and all(is_public_doc_name(part) and not part.endswith((" ", ".")) for part in path.parts)):
            return path.as_posix()
    raise ValueError("文档目录必须是工作区内的相对路径。")


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


class MarkdownScan:
    def __init__(self, root):
        self.root = root
        self.truncated = False

    def __iter__(self):
        pending = [self.root]
        for _ in range(MAX_DIRECTORIES):
            if not pending:
                break
            directory = pending.pop()
            try:
                with os.scandir(directory) as entries:
                    children = sorted(entries, key=lambda entry: entry.name)
            except OSError:
                continue
            folders = []
            for entry in children:
                if not is_public_doc_name(entry.name):
                    continue
                child = Path(entry.path)
                try:
                    if is_link(child) or not child.resolve(strict=True).is_relative_to(self.root):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(child)
                    elif (child.suffix.lower() == ".md" and entry.is_file(follow_symlinks=False)
                          and child.stat().st_nlink == 1):
                        yield child
                except (OSError, RuntimeError):
                    continue
            pending.extend(reversed(folders))
        self.truncated = bool(pending)


def list_markdown(root):
    scan = MarkdownScan(root)
    files = []
    truncated = False
    size = len(json.dumps({"files": [], "truncated": False}))
    for file in scan:
        path = file.relative_to(root).as_posix()
        size += len(json.dumps(path, ensure_ascii=False)) + (2 if files else 0)
        if len(files) >= MAX_FILES or size > MAX_RESULT_CHARS:
            truncated = True
            break
        files.append(path)
    return {"files": files, "truncated": truncated or scan.truncated}


def search_markdown(root, query, limit=5):
    query = query.strip()
    if not 1 <= len(query) <= 200 or not query.isprintable():
        raise ValueError("query must contain 1 to 200 printable characters")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("limit must be an integer from 1 to 10")
    needle = query.casefold()
    matches = []
    for number, file in enumerate(MarkdownScan(root), start=1):
        if number > MAX_FILES:
            break
        try:
            info = file.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            with file.open("rb") as handle:
                data = handle.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                continue
            text = data.decode("utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            if needle not in line.casefold():
                continue
            clean = "".join(character for character in line if character.isprintable()).strip()
            index = max(0, clean.casefold().find(needle) - 40)
            matches.append({"path": file.relative_to(root).as_posix(), "line": line_number,
                            "snippet": clean[index:index + 200]})
            if len(matches) == limit:
                return {"matches": matches}
    return {"matches": matches}
