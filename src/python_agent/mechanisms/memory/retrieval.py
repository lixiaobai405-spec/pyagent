# Adapted from learn-claude-code; MIT, shareAI Lab. See LICENSE and NOTICE.md.
import json
from .models import RECALL_CHAR_LIMIT, recent_user_text, extract_json_array, keyword_memory_selection
from .store import MemoryStore
from ...llm.client import ModelClient

class MemoryRetriever:
    def __init__(self, store: MemoryStore, model: ModelClient):
        self.store = store
        self.model = model

    def select_relevant_memories(self, messages: list, max_items: int = 5) -> list[str]:
        records = self.store.list_memory_files()
        query = recent_user_text(messages)
        if not records or not query:
            return []

        catalog = "\n".join(
            f"{index}: {' '.join(record['name'].split())} - "
            f"{' '.join(record['description'].split())}"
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
            indices = extract_json_array(
                response.text
            )
            selected = []
            for index in indices:
                if type(index) is int and 0 <= index < len(records):
                    filename = records[index]["filename"]
                    if filename not in selected:
                        selected.append(filename)
                    if len(selected) == max_items:
                        break
            return selected
        except Exception:
            return keyword_memory_selection(records, query, max_items)

    def load(self, messages: list) -> str:
        loaded = []
        remaining = RECALL_CHAR_LIMIT
        for filename in self.select_relevant_memories(messages):
            content = self.store.read_memory_file(filename)
            if not content or remaining <= 0:
                continue
            recalled = content[:remaining]
            loaded.append({"source": filename, "content": recalled})
            remaining -= len(recalled)
        return json.dumps(loaded, ensure_ascii=False, indent=2) if loaded else ""
