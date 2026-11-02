"""离线演示正式 MemoryStore、选择性召回与记忆合并。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel
from python_agent.mechanisms.memory import MemoryConsolidator, MemoryRetriever, MemoryStore


def main():
    candidate = {"name": "Python preference", "description": "Prefer Python for scripts", "type": "user", "scope": "persistent", "body": "Use Python for local automation scripts."}
    model = FakeModel([json.dumps([candidate]), "[0]", json.dumps([candidate])])
    with TemporaryDirectory(prefix="python-agent-memory-") as directory:
        store = MemoryStore(Path(directory) / ".memory")
        messages = [{"role": "user", "content": "Please remember: prefer Python for scripts."}]
        consolidator = MemoryConsolidator(store, model)
        assert consolidator.extract(messages) == 1
        recalled = MemoryRetriever(store, model).load(messages)
        assert json.loads(recalled)[0]["source"] == "python-preference.md"
        print("Recalled:", recalled)
        # Reach the normal production consolidation threshold, without changing it.
        for number in range(9):
            store.write_memory_file(f"Old preference {number}", "user", f"Old rule {number}", f"Old detail {number}")
        assert consolidator.consolidate() == 1
        print("Catalog:", store.read_memory_index())
        assert len(model.calls) == 3


if __name__ == "__main__":
    main()
