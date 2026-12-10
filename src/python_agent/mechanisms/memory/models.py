# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import yaml

MEMORY_TYPES = ("user", "feedback", "project", "reference")
MEMORY_STATUSES = ("active", "disabled")
MEMORY_WRITE_SOURCES = ("manual", "auto")
MEMORY_ID = re.compile(r"mem_[0-9a-f]{32}")
_OPENING = re.compile(r"\ufeff?---[ \t]*\r?\n")
_CLOSING = re.compile(r"^---[ \t]*(?:\r?\n|\Z)", re.MULTILINE)
TEMPORARY_MEMORY_MARKERS = (
    "this session",
    "current session",
    "this turn",
    "current turn",
    "this task",
    "current task",
    "for now",
    "just this time",
    "today only",
    "\u672c\u6b21\u4f1a\u8bdd",
    "\u5f53\u524d\u4f1a\u8bdd",
    "\u8fd9\u4e00\u8f6e",
    "\u5f53\u524d\u8f6e\u6b21",
    "\u672c\u6b21\u4efb\u52a1",
    "\u5f53\u524d\u4efb\u52a1",
    "\u6682\u65f6",
    "\u4eca\u56de\u3060\u3051",
    "\u3053\u306e\u30bb\u30c3\u30b7\u30e7\u30f3",
    "\u73fe\u5728\u306e\u30bf\u30b9\u30af",
)
RECALL_CHAR_LIMIT = 20000
CONSOLIDATE_THRESHOLD = 10
CONSOLIDATE_INPUT_CHAR_LIMIT = 20000


class MemoryConflictError(ValueError):
    """A proposed save no longer matches the working copy."""

    def __init__(self, message: str, *, current: "MemoryRecord | None" = None):
        super().__init__(message)
        self.current = current


@dataclass(frozen=True)
class MemoryDraft:
    name: str
    type: str
    description: str
    body: str

    def validate(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Memory name cannot be empty")
        if self.type not in MEMORY_TYPES:
            raise ValueError(f"Unknown memory type: {self.type}")
        if any(not isinstance(value, str) or not value.strip() for value in (self.description, self.body)):
            raise ValueError("Memory description and body cannot be empty")

    def metadata(self) -> dict:
        return {"name": self.name, "type": self.type, "description": self.description}

    @property
    def content_key(self) -> tuple[str, str, str, str]:
        return (self.name, self.type, self.description.replace("\r\n", "\n"), self.body.replace("\r\n", "\n"))

    def to_document(self) -> str:
        return render_memory_document(self)

    @classmethod
    def from_document(cls, text: str) -> "MemoryDraft":
        metadata, body = parse_frontmatter(text)
        draft = cls(metadata.get("name", ""), metadata.get("type", ""), metadata.get("description", ""), body)
        draft.validate()
        return draft


@dataclass(frozen=True)
class MemoryRecord:
    id: str | None
    filename: str
    name: str
    type: str
    description: str
    body: str
    status: str
    created_via: str
    updated_via: str
    merged_from: tuple[str, ...]
    revision: str

    @property
    def draft(self) -> MemoryDraft:
        return MemoryDraft(self.name, self.type, self.description, self.body)


def _frontmatter(text: str):
    """Return the parsed metadata and the original header/body boundaries."""
    opening = _OPENING.match(text)
    closing = _CLOSING.search(text, opening.end()) if opening else None
    if closing is None:
        return None, opening, closing
    try:
        metadata = yaml.safe_load(text[opening.end():closing.start()])
    except yaml.YAMLError:
        return None, opening, closing
    if metadata is None:
        metadata = {}
    return (metadata if isinstance(metadata, dict) else None), opening, closing


def _without_newline(text: str) -> str:
    # The ending newline is the Markdown file's terminator. Preserve the
    # indentation and any additional blank lines that are part of its body.
    return text[:-2] if text.endswith("\r\n") else text.removesuffix("\n")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    metadata, _, closing = _frontmatter(text)
    if metadata is None:
        return {}, _without_newline(text)
    newline = "\r\n" if closing.group().endswith("\r\n") else "\n"
    body = text[closing.end():].removeprefix(newline)
    return metadata, body.removesuffix(newline)


def render_memory_document(draft: MemoryDraft, metadata: dict | None = None) -> str:
    header = yaml.safe_dump({**(metadata or {}), **draft.metadata()}, sort_keys=False, allow_unicode=True)
    return f"---\n{header}---\n\n{draft.body}\n"


def set_memory_metadata(text: str, changes: dict) -> str:
    """Update frontmatter without reformatting the saved Markdown body."""
    metadata, opening, closing = _frontmatter(text)
    if metadata is None:
        newline = "\r\n" if text.endswith("\r\n") else "\n"
        header = yaml.safe_dump(changes, sort_keys=False, allow_unicode=True, line_break=newline)
        return f"---{newline}{header}---{newline}{newline}{text}"

    newline = "\r\n" if opening.group().endswith("\r\n") else "\n"
    if changes.keys().isdisjoint(metadata):
        # The upgrade path can retain old YAML formatting and comments too.
        addition = yaml.safe_dump(changes, sort_keys=False, allow_unicode=True, line_break=newline)
        result = text[:closing.start()] + addition + text[closing.start():]
        found, _, _ = _frontmatter(result)
        if found is not None and changes.items() <= found.items():
            return result
    header = yaml.safe_dump({**metadata, **changes}, sort_keys=False, allow_unicode=True, line_break=newline)
    return text[:opening.end()] + header + text[closing.start():]


def read_memory_record(filename: str, document: bytes) -> MemoryRecord:
    metadata, body = parse_frontmatter(document.decode("utf-8"))
    memory_id = metadata.get("id")
    if not isinstance(memory_id, str) or not MEMORY_ID.fullmatch(memory_id):
        memory_id = None
    sources = metadata.get("merged_from")
    return MemoryRecord(
        id=memory_id,
        filename=filename,
        name=str(metadata.get("name") or filename.rsplit(".", 1)[0]),
        type=str(metadata.get("type") or "project"),
        description=str(metadata.get("description") or ""),
        body=body,
        status="disabled" if metadata.get("status") == "disabled" else "active",
        created_via=str(metadata.get("created_via") or "legacy") if memory_id else "legacy",
        updated_via=str(metadata.get("updated_via") or "legacy") if memory_id else "legacy",
        merged_from=tuple(source for source in sources if isinstance(source, str) and MEMORY_ID.fullmatch(source))
        if memory_id and isinstance(sources, list) else (),
        revision=sha256(document).hexdigest(),
    )


def memory_slug(name: str) -> str:
    slug = re.sub(r"[^\w]+", "-", name.lower()).strip("-_")
    return slug or "memory"

def is_temporary_memory(text: str) -> bool:
    text = " ".join(text.lower().split())
    return any(marker in text for marker in TEMPORARY_MEMORY_MARKERS)

def memory_document(name: str, mem_type: str, description: str, body: str) -> str:
    metadata = yaml.safe_dump(
        {"name": name, "description": description, "type": mem_type},
        sort_keys=False,
        allow_unicode=True,
    ).strip()
    return f"---\n{metadata}\n---\n\n{body.strip()}\n"

def block_text(block) -> str:
    if isinstance(block, dict):
        return str(block.get("text", "")) if block.get("type") == "text" else ""
    return (
        str(getattr(block, "text", ""))
        if getattr(block, "type", None) == "text"
        else ""
    )

def message_text(message: dict) -> str:
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(filter(None, (block_text(block) for block in content)))
    return ""

def extract_json_array(text: str) -> list:
    decoder = json.JSONDecoder()
    for position, character in enumerate(text):
        if character != "[":
            continue
        try:
            value, _ = decoder.raw_decode(text[position:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, list):
            return value
    return []

def recent_user_text(messages: list, max_turns: int = 3) -> str:
    turns = []
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        text = message_text(message).strip()
        if text:
            turns.append(text)
        if len(turns) == max_turns:
            break
    return "\n".join(reversed(turns))[:4000]

def keyword_memory_selection(
    records: list[dict], query: str, max_items: int
) -> list[str]:
    words = set(
        re.findall(r"[a-z0-9_]{3,}|[\u4e00-\u9fff]{2,}", query.lower())
    )
    ranked = []
    for record in records:
        catalog_text = f"{record['name']} {record['description']}".lower()
        score = sum(word in catalog_text for word in words)
        if score:
            ranked.append((score, record["filename"]))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [filename for _, filename in ranked[:max_items]]

def dialogue_text(messages: list, max_messages: int = 12) -> str:
    lines = []
    for message in messages[-max_messages:]:
        text = message_text(message).strip()
        if text:
            lines.append(f"{message.get('role', 'unknown')}: {text}")
    return "\n".join(lines)[:8000]

def validate_memory_record(
    record, require_scope: bool = False
) -> dict | None:
    if not isinstance(record, dict):
        return None
    name = str(record.get("name", "")).strip()
    mem_type = str(record.get("type", "")).strip()
    description = str(record.get("description", "")).strip()
    body = str(record.get("body", "")).strip()
    scope = str(record.get("scope", "")).strip()
    if not name or mem_type not in MEMORY_TYPES or not description or not body:
        return None
    if require_scope and scope not in ("persistent", "current_task"):
        return None

    validated = {
        "name": name,
        "type": mem_type,
        "description": description,
        "body": body,
    }
    if scope:
        validated["scope"] = scope
    return validated
