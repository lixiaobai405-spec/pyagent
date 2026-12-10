# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
import json
from dataclasses import dataclass
from .models import (
    RECALL_CHAR_LIMIT,
    MemoryRecord,
    extract_json_array,
    keyword_memory_selection,
    recent_user_text,
)
from .store import MemoryStore
from ...llm.client import ModelClient


@dataclass
class TurnRecall:
    query: str
    candidates: dict[str, tuple[str | None, str]] | None = None
    selected: tuple[str, ...] = ()
    suspended: bool = False


class MemoryRetriever:
    def __init__(self, store: MemoryStore, model: ModelClient):
        self.store = store
        self.model = model

    def select_relevant_memories(
        self, messages: list, max_items: int = 5, *, snapshot: tuple[MemoryRecord, ...] | None = None
    ) -> list[str]:
        snapshot = self.store.snapshot() if snapshot is None else snapshot
        records = tuple(record for record in snapshot if record.status == "active")
        return self._select(recent_user_text(messages), records, max_items)

    def _select(self, query, records, max_items):
        if not records or not query:
            return []

        catalog = "\n".join(
            f"{index}: {' '.join(record.name.split())} - "
            f"{' '.join(record.description.split())}"
            for index, record in enumerate(records)
        )
        prompt = (
            "Select memory records that are relevant to the current user request. "
            "Return only a JSON array of catalog indices, such as [0, 2]. "
            "Return [] when none are relevant.\n\n"
            f"Current request:\n{query}\n\nMemory catalog:\n{catalog[:12000]}"
        )

        try:
            response = self.model.complete(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
            )
            indices = extract_json_array(response.text)
            selected = []
            for index in indices:
                if type(index) is int and 0 <= index < len(records):
                    filename = records[index].filename
                    if filename not in selected:
                        selected.append(filename)
                    if len(selected) == max_items:
                        break
            return selected
        except Exception:
            candidates = [
                {"name": record.name, "description": record.description, "filename": record.filename}
                for record in records
            ]
            return keyword_memory_selection(candidates, query, max_items)

    def load(self, messages: list, *, snapshot: tuple[MemoryRecord, ...] | None = None) -> str:
        _, recalled = self.load_with_catalog(messages, snapshot=snapshot)
        return recalled

    def load_with_catalog(
        self, messages: list, *, snapshot: tuple[MemoryRecord, ...] | None = None
    ) -> tuple[str, str]:
        """Build both prompt sections from the records that survived selection unchanged."""
        snapshot = self.store.snapshot() if snapshot is None else snapshot
        turn = TurnRecall(recent_user_text(messages))
        self.select_for_turn(turn, snapshot)
        return self.render_for_turn(turn, self.store.snapshot()) if snapshot else ("", "")

    def select_for_turn(self, turn: TurnRecall, snapshot: tuple[MemoryRecord, ...]):
        records = tuple(record for record in snapshot if record.status == "active")
        turn.candidates = {record.filename: (record.id, record.revision) for record in records}
        turn.selected = tuple(self._select(turn.query, records, 5))

    def render_for_turn(self, turn: TurnRecall, snapshot: tuple[MemoryRecord, ...]) -> tuple[str, str]:
        candidates = turn.candidates or {}
        valid = {
            record.filename: record
            for record in snapshot
            if record.status == "active" and candidates.get(record.filename) == (record.id, record.revision)
        }
        # Once invalidated, a record stays out even if it becomes visible again this turn.
        turn.candidates = {filename: version for filename, version in candidates.items() if filename in valid}
        return self.store.format_catalog(valid.values()), self._render_recall(turn.selected, valid)

    @staticmethod
    def _render_recall(selected: tuple[str, ...], valid: dict[str, MemoryRecord]) -> str:
        loaded = []
        remaining = RECALL_CHAR_LIMIT
        for filename in selected:
            if remaining <= 0:
                break
            record = valid.get(filename)
            if record is None:
                continue
            content = record.draft.to_document().replace("\r\n", "\n").replace("\r", "\n")
            recalled = content[:remaining]
            loaded.append({"source": filename, "content": recalled})
            remaining -= len(recalled)
        return json.dumps(loaded, ensure_ascii=False, indent=2) if loaded else ""
