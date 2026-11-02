# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
from pathlib import Path
from .models import MEMORY_TYPES, memory_slug, memory_document, parse_frontmatter

class MemoryStore:
    """A directory of YAML-frontmatter records and a MEMORY.md catalog."""

    def __init__(self, root: Path):
        self.root = Path(root).absolute()
        self.workspace = self.root.parent.resolve()
        self.index = self.root / "MEMORY.md"

    def memory_path(self, filename: str, allow_index: bool = False) -> Path:
        if not isinstance(filename, str) or not filename or Path(filename).name != filename or any(char in filename for char in ("/", "\\", ":")):
            raise ValueError(f"Invalid memory filename: {filename}")
        if filename.casefold() == self.index.name.casefold() and not allow_index:
            raise ValueError("The memory index is not a memory record")

        root = self.root.resolve()
        if not root.is_relative_to(self.workspace.resolve()):
            raise ValueError("Memory directory escapes the workspace")
        path = (root / filename).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Memory path escapes the store: {filename}")
        return path

    def write_memory_file(self, name: str, mem_type: str, description: str, body: str) -> Path:
        if not name.strip():
            raise ValueError("Memory name cannot be empty")
        if mem_type not in MEMORY_TYPES:
            raise ValueError(f"Unknown memory type: {mem_type}")
        if not description.strip() or not body.strip():
            raise ValueError("Memory description and body cannot be empty")

        self.root.mkdir(parents=True, exist_ok=True)
        path = self.memory_path(f"{memory_slug(name)}.md")
        path.write_text(
            memory_document(name, mem_type, description, body), encoding="utf-8"
        )
        self.rebuild_memory_index()
        return path

    def rebuild_memory_index(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        lines = []
        for path in sorted(self.root.glob("*.md")):
            if path.name == self.index.name:
                continue
            try:
                path = self.memory_path(path.name)
            except ValueError:
                continue
            metadata, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            name = " ".join(str(metadata.get("name") or path.stem).split())
            first_line = next((line for line in body.splitlines() if line.strip()), "")
            description = " ".join(
                str(metadata.get("description") or first_line).split()
            )
            lines.append(f"- [{name}]({path.name}) - {description}")
        self.memory_path(self.index.name, allow_index=True).write_text(
            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
        )

    def read_memory_index(self) -> str:
        try:
            path = self.memory_path(self.index.name, allow_index=True)
        except ValueError:
            return ""
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""

    def read_memory_file(self, filename: str) -> str | None:
        try:
            path = self.memory_path(filename)
        except ValueError:
            return None
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def list_memory_files(self) -> list[dict]:
        records = []
        if not self.root.exists():
            return records
        for path in sorted(self.root.glob("*.md")):
            if path.name == self.index.name:
                continue
            try:
                path = self.memory_path(path.name)
            except ValueError:
                continue
            metadata, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            records.append({
                "filename": path.name,
                "name": str(metadata.get("name") or path.stem),
                "description": str(metadata.get("description") or ""),
                "type": str(metadata.get("type") or "project"),
                "body": body.strip(),
            })
        return records
