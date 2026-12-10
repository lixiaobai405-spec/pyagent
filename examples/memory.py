"""离线演示工作区记忆的人工新增、自动更正、召回过滤和合并。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel
from python_agent.mechanisms.memory import MemoryConsolidator, MemoryRetriever, MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft
from python_agent.mechanisms.memory.retrieval import TurnRecall


def main():
    with TemporaryDirectory(prefix="python-agent-memory-") as directory:
        store = MemoryStore(Path(directory) / "state" / "memory")
        draft = MemoryDraft(
            "Local development server", "project", "Port for local development",
            "The local development server listens on port 8801.",
        )
        record, created = store.create(draft, via="manual")
        assert created and record.id and record.created_via == "manual" and record.status == "active"
        print(f"人工新增 {record.id}，{record.body}")

        query = "The local development server now permanently uses port 8000 instead of 8801."
        messages = [{"role": "user", "content": query}]
        corrected_body = "The local development server listens on port 8000."
        correction = {
            **draft.metadata(), "body": corrected_body, "scope": "persistent",
            "op": "update", "target_id": record.id, "evidence": query,
        }
        extraction_model = FakeModel([json.dumps([correction])])
        assert MemoryConsolidator(store, extraction_model).extract(messages, user_request=query) == 1
        updated = store.get(record.id)
        assert updated and updated.id == record.id and updated.body == corrected_body
        assert (updated.created_via, updated.updated_via) == ("manual", "auto")
        assert len(extraction_model.calls) == 1
        extraction_prompt = extraction_model.calls[0]["messages"][0]["content"]
        assert json.dumps(query) in extraction_prompt and record.id in extraction_prompt
        print(f"自动更正沿用 {updated.id}，{updated.body}")

        recall_model = FakeModel(["[0]"])
        retriever = MemoryRetriever(store, recall_model)
        disabled = store.set_status(updated.id, "disabled", expected_revision=updated.revision)
        assert disabled.id == updated.id and disabled.status == "disabled"
        assert retriever.load_with_catalog(messages) == ("", "")
        assert store.create(updated.draft, via="auto") == (disabled, False)
        assert not recall_model.calls
        print("已停用，召回目录为空，重复新增仍找到原记录。")

        restored = store.set_status(disabled.id, "active", expected_revision=disabled.revision)
        assert restored.id == disabled.id and restored.status == "active"
        turn = TurnRecall(query)
        retriever.select_for_turn(turn, store.snapshot())
        catalog, recalled = retriever.render_for_turn(turn, store.snapshot())
        assert restored.filename in catalog
        assert json.loads(recalled) == [{"source": restored.filename, "content": restored.draft.to_document()}]
        assert len(recall_model.calls) == 1
        assert restored.description in recall_model.calls[0]["messages"][0]["content"]
        assert retriever.render_for_turn(turn, store.snapshot()) == (catalog, recalled)
        assert len(recall_model.calls) == 1
        print(f"已恢复并召回 {restored.id}")

        # The prompt builder supplies the same filtered view to the catalog and retrieval.
        excluded_ids = {restored.id}
        eligible = tuple(item for item in store.snapshot() if item.status == "active" and item.id not in excluded_ids)
        assert retriever.render_for_turn(turn, eligible) == ("", "")
        assert retriever.render_for_turn(turn, store.snapshot()) == ("", "")
        assert len(recall_model.calls) == 1
        print(f"会话排除 {restored.id} 后，召回目录和正文为空。")

        host, created = store.create(MemoryDraft(
            "Local development server host", "project", "Host for local development",
            "Bind the local development server to 127.0.0.1.",
        ), via="manual")
        assert created and host.id
        # The two merge sources and eight unrelated records meet the runtime threshold of ten.
        references = {
            store.create(MemoryDraft(
                f"Feature {number} reference", "reference", f"Documentation for feature {number}",
                f"See docs/feature-{number}.md for feature {number}.",
            ), via="manual")[0]
            for number in range(1, 9)
        }
        source_ids = [restored.id, host.id]
        merged_draft = MemoryDraft(
            "Local development server address", "project", "Host and port for local development",
            "The local development server listens on 127.0.0.1:8000.",
        )
        merge_model = FakeModel([
            json.dumps([{"op": "merge", "source_ids": source_ids}]),
            json.dumps({**merged_draft.metadata(), "body": merged_draft.body}),
        ])
        assert MemoryConsolidator(store, merge_model).consolidate() == 1
        merged = store.find_merge_result(restored.id)
        assert merged and merged.id not in source_ids and merged.draft == merged_draft
        assert merged.merged_from == tuple(source_ids) and store.find_merge_result(host.id) == merged
        assert all(store.get(source_id) is None for source_id in source_ids)
        assert set(store.snapshot()) == {merged, *references}
        assert len(merge_model.calls) == 2
        generation_prompt = merge_model.calls[1]["messages"][0]["content"]
        sources = json.loads(generation_prompt.split("\n\nSource records:\n", 1)[1])
        assert [source["id"] for source in sources] == source_ids
        print(f"自动合并生成 {merged.id}，来源为 {', '.join(source_ids)}")

        eligible = tuple(item for item in store.snapshot() if item.status == "active" and item.id not in excluded_ids)
        # Filenames contain random IDs, so use the new record's actual index in the catalog.
        merged_recall_model = FakeModel([json.dumps([eligible.index(merged)])])
        catalog, recalled = MemoryRetriever(store, merged_recall_model).load_with_catalog(messages, snapshot=eligible)
        assert merged.filename in catalog and restored.filename not in catalog
        assert json.loads(recalled) == [{"source": merged.filename, "content": merged_draft.to_document()}]
        assert len(merged_recall_model.calls) == 1
        print(f"保留旧 ID 的排除时仍能召回新记录 {merged.id}")


if __name__ == "__main__":
    main()
