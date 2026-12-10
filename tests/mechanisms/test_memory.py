import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import os
from pathlib import Path
from threading import Event

import pytest

from python_agent.core.models import ModelResponse
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.memory import MemoryConsolidator, MemoryRetriever, MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft, validate_memory_record


class FakeModel:
    def __init__(self, text="[]", error=None):
        self.text, self.error = text, error
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.error:
            raise self.error
        return ModelResponse([{"type": "text", "text": self.text}])


def record(name="Use Python", **changes):
    return {"name": name, "description": name + " preference", "body": name + " always", "type": "user", "scope": "persistent", **changes}


def fill_store(store):
    return tuple(store.create(MemoryDraft(f"Preference {i}", "user", f"Description {i}", f"Body {i}"),
                              via="auto" if i % 2 else "manual")[0] for i in range(10))


class ConsolidationModel(FakeModel):
    def __init__(self, *responses):
        super().__init__()
        self.responses = iter(responses)

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        response = next(self.responses)
        if callable(response):
            response = response(messages[0]["content"])
        if isinstance(response, Exception):
            raise response
        if isinstance(response, ModelResponse):
            return response
        text = response if isinstance(response, str) else json.dumps(response)
        return ModelResponse([{"type": "text", "text": text}])


def group(operation, *sources):
    return {"op": operation, "source_ids": [record.id for record in sources]}


def consolidation_draft(name):
    return {key: value for key, value in record(name).items() if key != "scope"}


def memory_files(store):
    return {path.name: path.read_bytes() for path in store.root.glob("*.md")}


def test_store_roundtrip_index_and_independent_instances(tmp_path):
    a, b = MemoryStore(tmp_path / "a"), MemoryStore(tmp_path / "b")
    path = a.write_memory_file("中文 Python", "user", "中文 description", "正文")
    assert path.name == "中文-python.md"
    assert "[中文 Python](中文-python.md)" in a.read_memory_index()
    assert a.list_memory_files()[0]["body"] == "正文"
    assert a.read_memory_file(path.name).startswith("---\n")
    assert b.list_memory_files() == []
    assert b.read_memory_index() == ""


@pytest.mark.parametrize("filename", ["../outside.md", "a/b.md", "a\\b.md", "C:secret", "MEMORY.md", "memory.md"])
def test_store_rejects_paths_and_index(tmp_path, filename):
    store = MemoryStore(tmp_path / "mem")
    with pytest.raises(ValueError):
        store.memory_path(filename)
    assert store.read_memory_file(filename) is None


def test_symlink_boundary(tmp_path):
    store = MemoryStore(tmp_path / "mem")
    store.root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    try:
        (store.root / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    assert store.read_memory_file("linked.md") is None
    assert store.list_memory_files() == []


def test_record_validation():
    assert validate_memory_record(record(type="invalid")) is None
    assert validate_memory_record(record(scope="unknown"), require_scope=True) is None


def test_recall_selection_dedup_fallback_and_text_blocks(tmp_path):
    store = MemoryStore(tmp_path)
    store.write_memory_file("Python", "user", "Python preference", "Use Python")
    store.write_memory_file("Other", "project", "Unrelated", "Other body")
    messages = [{"role": "user", "content": [{"type": "text", "text": "Python"}]}]
    model = FakeModel("[1, 1, true, -1, 999]")
    recalled = json.loads(MemoryRetriever(store, model).load(messages))
    # Filename order is other.md, python.md; bool is not a catalog index.
    assert [item["source"] for item in recalled] == ["python.md"]
    fallback = MemoryRetriever(store, FakeModel(error=RuntimeError("offline")))
    assert json.loads(fallback.load(messages))[0]["source"] == "python.md"
    assert fallback.load([]) == ""


def test_extraction_filters_temporary_invalid_and_duplicate_records(tmp_path):
    store = MemoryStore(tmp_path)
    model = FakeModel(json.dumps([
        record(),
        record(op="create"),
        record("Temporary", scope="current_task"),
        record("Temporary", body="For now only"),
        record("Malformed", description={"not": "text"}),
        record("Missing operation", target_id="update"),
        record("Unknown operation", op="merge"),
        {"bad": 1},
    ]))
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.extract([{"role": "user", "content": "Use Python always"}]) == 1
    saved, = store.snapshot()
    assert saved.id and saved.created_via == saved.updated_via == "auto"
    assert consolidator.extract([]) == 0
    assert MemoryConsolidator(store, FakeModel(error=RuntimeError("offline"))).extract([{"role": "user", "content": "text"}]) == 0


PORT_EVIDENCE = "本地开发端口已改为 8000"


def port_draft(port=8801):
    return MemoryDraft("本地开发端口", "project", f"本地开发服务使用 {port} 端口", f"启动后访问 {port} 端口。")


def correction(target_id, **changes):
    draft = port_draft(8000)
    return {"op": "update", "target_id": target_id, "scope": "persistent",
            "evidence": PORT_EVIDENCE, **draft.metadata(), "body": draft.body, **changes}


def user_turn(text):
    return [{"role": "user", "content": text}]


@pytest.mark.parametrize("via", ["manual", "auto"])
def test_extraction_corrects_the_same_active_id_from_either_origin(tmp_path, via):
    store = MemoryStore(tmp_path)
    before, _ = store.create(port_draft(), via=via)
    model = FakeModel(json.dumps([correction(before.id)]))
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.extract(user_turn(PORT_EVIDENCE), user_request=PORT_EVIDENCE) == 1
    after, = store.snapshot()
    assert after.id == before.id and after.filename == before.filename
    assert after.created_via == via and after.updated_via == "auto" and after.status == "active"
    assert after.draft == port_draft(8000) and after.revision != before.revision
    prompt = model.calls[0][0][0]["content"]
    assert all(value in prompt for value in (before.id, before.description, before.body, PORT_EVIDENCE))
    assert len(model.calls) == 1
    assert consolidator.extract(user_turn(PORT_EVIDENCE), user_request=PORT_EVIDENCE) == 0


def test_extraction_excludes_disabled_records_and_deduplicates_all_states(tmp_path):
    store = MemoryStore(tmp_path)
    disabled, _ = store.create(port_draft(), via="manual")
    disabled = store.set_status(disabled.id, "disabled", expected_revision=disabled.revision)
    same_title = {"op": "create", "scope": "persistent", **disabled.draft.metadata(), "body": "本地反向代理监听 8888。"}
    duplicate = {**same_title, "body": disabled.body}
    duplicate.update(op="create", evidence=disabled.body)
    same_title["evidence"] = same_title["body"]
    query = f"{disabled.body}\n{same_title['body']}"
    model = FakeModel(json.dumps([duplicate, same_title, correction(disabled.id)]))
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.extract(user_turn(query), user_request=query) == 1
    prompt = model.calls[0][0][0]["content"]
    catalog = prompt.split("Existing memory catalog:\n", 1)[1].split("\n\nDialogue for context:", 1)[0]
    assert all(value not in catalog for value in (disabled.id, disabled.description, disabled.body))
    assert store.get(disabled.id) == disabled
    other, = [saved for saved in store.snapshot() if saved.id != disabled.id]
    assert other.name == disabled.name and other.description == disabled.description
    assert other.body == same_title["body"] and other.created_via == "auto"


@pytest.mark.parametrize(("changes", "query"), [
    ({"op": "conflict", "change": "可能改为 8000"}, PORT_EVIDENCE),
    ({"evidence": ""}, PORT_EVIDENCE),
    ({"evidence": "8000"}, PORT_EVIDENCE),
    ({"evidence": "开发"}, f"日志里的{PORT_EVIDENCE}是什么意思？"),
    ({}, f"这段日志是什么意思？\n```text\n{PORT_EVIDENCE}\n```"),
    ({}, f"这段引用需要核实。\n> {PORT_EVIDENCE}"),
    ({}, "下一步是什么？"),
    ({}, None),
    ({"scope": "current_task"}, PORT_EVIDENCE),
    ({"body": ["can't write a list"]}, PORT_EVIDENCE),
])
def test_extraction_reports_known_target_conflicts_without_saving(tmp_path, capsys, changes, query):
    store = MemoryStore(tmp_path)
    before, _ = store.create(port_draft(), via="manual")
    model = FakeModel(json.dumps([correction(before.id, **changes)]))
    # The evidence may be present in history or an injected role=user message.
    assert MemoryConsolidator(store, model).extract(user_turn(PORT_EVIDENCE), user_request=query) == 0
    assert store.get(before.id) == before
    terminal = capsys.readouterr().out
    assert before.id in terminal and "8000" in terminal


@pytest.mark.parametrize("change", ["edit", "disable", "delete"])
def test_extraction_rechecks_the_target_revision_after_model_completion(tmp_path, change, monkeypatch, capsys):
    store = MemoryStore(tmp_path)
    before, _ = store.create(port_draft(), via="manual")
    independent = "Keep using pytest for the test suite."
    query = f"{PORT_EVIDENCE}\n{independent}"
    model = FakeModel(json.dumps([correction(before.id), record("An unrelated fact", op="create", evidence=independent)]))
    complete = model.complete
    current = None

    def change_target(*args, **kwargs):
        nonlocal current
        if change == "edit":
            current = store.update(before.id, port_draft(8200), expected_revision=before.revision, via="manual")
        elif change == "disable":
            current = store.set_status(before.id, "disabled", expected_revision=before.revision)
        else:
            store.delete(before.id, expected_revision=before.revision)
        return complete(*args, **kwargs)

    monkeypatch.setattr(model, "complete", change_target)
    assert MemoryConsolidator(store, model).extract(user_turn(query), user_request=query) == 1
    assert store.get(before.id) == current
    assert before.id in capsys.readouterr().out


def test_deleted_memory_needs_fresh_evidence_to_be_recreated(tmp_path):
    store = MemoryStore(tmp_path)
    original, _ = store.create(port_draft(), via="manual")
    store.delete(original.id, expected_revision=original.revision)
    operation = {**original.draft.metadata(), "body": original.body, "scope": "persistent",
                 "op": "create", "evidence": original.body}
    model = FakeModel(json.dumps([operation]))
    consolidator = MemoryConsolidator(store, model)
    history = [*user_turn(original.body), *user_turn("下一步是什么？")]

    assert consolidator.extract(history, user_request="下一步是什么？") == 0
    assert consolidator.extract(history, user_request=None) == 0
    assert store.snapshot() == ()

    assert consolidator.extract(history, user_request=original.body) == 1
    saved, = store.snapshot()
    assert saved.id != original.id and saved.draft == original.draft


def test_extraction_requires_a_target_from_the_bounded_catalog(tmp_path):
    store = MemoryStore(tmp_path)
    for number in range(16):
        store.create(MemoryDraft(f"Note {number}", "project", "d" * 350, "b" * 1500), via="manual")
    model = FakeModel()
    consolidator = MemoryConsolidator(store, model)
    query = "The permanent setting has changed"
    assert consolidator.extract(user_turn(query), user_request=query) == 0
    sent_prompt = model.calls[-1][0][0]["content"]
    shown = [saved for saved in store.snapshot() if saved.id in sent_prompt]
    hidden = [saved for saved in store.snapshot() if saved.id not in sent_prompt]
    assert shown and hidden and "b" * 1500 not in sent_prompt
    original = store.snapshot()
    model.text = json.dumps([correction(hidden[0].id, evidence=query), correction(["invalid"])])
    assert consolidator.extract(user_turn(query), user_request=query) == 0
    assert store.snapshot() == original


def test_extraction_reports_when_a_legacy_target_requires_an_id(tmp_path, capsys):
    store = MemoryStore(tmp_path)
    draft = port_draft()
    path = store.write_memory_file(draft.name, draft.type, draft.description, draft.body)
    before, = store.snapshot()
    model = FakeModel(json.dumps([correction(path.name)]))
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.extract(user_turn(PORT_EVIDENCE), user_request=PORT_EVIDENCE) == 0
    prompt = model.calls[0][0][0]["content"]
    assert path.name in prompt and draft.body in prompt
    terminal = capsys.readouterr().out
    assert path.name in terminal and "--memory upgrade" in terminal
    assert store.snapshot() == (before,)


def test_extraction_rejects_an_array_nested_inside_malformed_output(tmp_path):
    store = MemoryStore(tmp_path)
    saved, _ = store.create(port_draft(), via="manual")
    model = FakeModel(json.dumps({"unexpected": [correction(saved.id)]}))
    assert MemoryConsolidator(store, model).extract(user_turn(PORT_EVIDENCE), user_request=PORT_EVIDENCE) == 0
    assert store.get(saved.id) == saved


def test_consolidation_threshold_counts_only_active_managed_records(tmp_path):
    store = MemoryStore(tmp_path)
    model = ConsolidationModel([])
    consolidator = MemoryConsolidator(store, model)
    assert consolidator.consolidate() == 0
    first, *_ = fill_store(store)
    store.write_memory_file("Legacy catalog", "user", "A description", "A body")
    disabled = store.set_status(first.id, "disabled", expected_revision=first.revision)
    before = memory_files(store)
    assert consolidator.consolidate() == 0
    assert model.calls == []
    assert memory_files(store) == before
    store.set_status(first.id, "active", expected_revision=disabled.revision)
    before = memory_files(store)
    assert consolidator.consolidate() == 0
    assert len(model.calls) == 1
    assert memory_files(store) == before


def test_consolidation_refines_and_merges_only_the_planned_groups(tmp_path):
    store = MemoryStore(tmp_path)
    first, second, manual, automatic, *untouched = fill_store(store)
    before = memory_files(store)
    model = ConsolidationModel([group("merge", first, second), group("refine", manual), group("refine", automatic)],
                               consolidation_draft("Merged"), consolidation_draft("Refined manual"),
                               consolidation_draft("Refined automatic"))

    assert MemoryConsolidator(store, model).consolidate() == 3
    assert len(model.calls) == 4
    for call, sources in zip(model.calls[1:], ((first, second), (manual,), (automatic,))):
        prompt = call[0][0]["content"]
        for saved in (first, second, manual, automatic, *untouched):
            for value in (saved.id, saved.name, saved.description, saved.body):
                assert (value in prompt) == (saved in sources)

    merged = store.find_merge_result(first.id)
    assert merged.id not in {saved.id for saved in (first, second, manual, automatic, *untouched)}
    assert merged.merged_from == (first.id, second.id)
    assert merged.created_via == merged.updated_via == "auto"
    assert merged.name == "Merged"
    assert store.find_merge_result(second.id) == merged
    assert store.get(first.id) is None and store.get(second.id) is None
    for source, expected_name in ((manual, "Refined manual"), (automatic, "Refined automatic")):
        refined = store.get(source.id)
        assert refined.name == expected_name and refined.filename == source.filename
        assert refined.created_via == source.created_via and refined.updated_via == "auto"
        assert refined.merged_from == source.merged_from
    assert all((store.root / item.filename).read_bytes() == before[item.filename] for item in untouched)


@pytest.mark.parametrize("invalid", [
    "disabled", "legacy", "missing", "overlap", "repeated", "merge-one", "refine-two", "operation", "extra", "malformed",
])
def test_consolidation_rejects_an_entire_invalid_plan_before_generating_drafts(tmp_path, invalid):
    store = MemoryStore(tmp_path)
    first, second, third, *_ = fill_store(store)
    legacy = store.write_memory_file("Legacy-only", "user", "Legacy description", "Legacy body")
    retired, _ = store.create(MemoryDraft("Disabled-only", "user", "Disabled description", "Disabled body"), via="auto")
    store.set_status(retired.id, "disabled", expected_revision=retired.revision)
    invalid_groups = {
        "disabled": group("merge", second, retired),
        "legacy": {"op": "refine", "source_ids": [legacy.name]},
        "missing": {"op": "refine", "source_ids": ["mem_" + "0" * 32]},
        "overlap": group("merge", first, second),
        "repeated": group("merge", second, second),
        "merge-one": group("merge", second),
        "refine-two": group("refine", second, third),
        "operation": group("delete", second),
        "extra": {**group("refine", second), "retire_ids": [third.id]},
        "malformed": {"op": "refine", "source_ids": [[second.id]]},
    }
    model = ConsolidationModel([group("refine", first), invalid_groups[invalid]])
    original = memory_files(store)
    assert MemoryConsolidator(store, model).consolidate() == 0
    (messages, _), = model.calls
    prompt = messages[0]["content"]
    for value in (retired.id, retired.name, retired.description, retired.body, legacy.name, "Legacy body"):
        assert value not in prompt
    assert memory_files(store) == original


def test_consolidation_cannot_reference_managed_records_outside_the_bounded_catalog(tmp_path, monkeypatch):
    from python_agent.mechanisms.memory import consolidation

    store = MemoryStore(tmp_path)
    records = fill_store(store)
    before = memory_files(store)
    monkeypatch.setattr(consolidation, "CONSOLIDATE_INPUT_CHAR_LIMIT", 500)

    def plan_for_unseen_record(prompt):
        shown = [saved for saved in records if saved.id in prompt]
        hidden = [saved for saved in records if saved.id not in prompt]
        assert shown and hidden
        return [group("merge", shown[0], hidden[0])]

    model = ConsolidationModel(plan_for_unseen_record)
    assert MemoryConsolidator(store, model).consolidate() == 0
    assert len(model.calls) == 1
    prompt = model.calls[0][0][0]["content"]
    count = sum(saved.id in prompt for saved in records)
    assert 0 < count < len(records)
    assert len(prompt.partition("Memory catalog:\n")[2]) <= 500
    assert memory_files(store) == before


@pytest.mark.parametrize("change", ["edit", "disable", "delete"])
@pytest.mark.parametrize("timing", ["planning", "generation"])
def test_consolidation_skips_a_changed_group_and_continues_with_other_groups(tmp_path, change, timing):
    store = MemoryStore(tmp_path)
    first, second, third, *untouched = fill_store(store)
    current = None

    def change_source(result):
        def respond(_prompt):
            nonlocal current
            if change == "edit":
                current = store.update(second.id, port_draft(8200), expected_revision=second.revision, via="manual")
            elif change == "disable":
                current = store.set_status(second.id, "disabled", expected_revision=second.revision)
            else:
                store.delete(second.id, expected_revision=second.revision)
            return result
        return respond

    plan = [group("merge", first, second), group("refine", third)]
    independent_draft = consolidation_draft("Independent refinement")
    if timing == "planning":
        model = ConsolidationModel(change_source(plan), independent_draft)
    else:
        model = ConsolidationModel(plan, change_source(consolidation_draft("Stale merge")), independent_draft)

    assert MemoryConsolidator(store, model).consolidate() == 1
    assert len(model.calls) == (2 if timing == "planning" else 3)
    last_prompt = model.calls[-1][0][0]["content"]
    assert third.id in last_prompt and first.id not in last_prompt and second.id not in last_prompt
    assert store.get(first.id) == first and store.get(second.id) == current
    assert store.find_merge_result(first.id) is None
    assert store.get(third.id).name == independent_draft["name"]
    assert all(store.get(item.id) == item for item in untouched)


@pytest.mark.parametrize("failure", ["timeout", "nested", "malformed", "extra", "truncated", "incomplete"])
@pytest.mark.parametrize("step", ["plan", "draft"])
def test_failed_model_responses_preserve_memory_and_keep_notification_short(tmp_path, capsys, failure, step):
    store = MemoryStore(tmp_path)
    first, second, *_ = fill_store(store)
    plan = [group("merge", first, second)]
    draft = consolidation_draft("Merged")
    valid = plan if step == "plan" else draft
    failures = {
        "timeout": TimeoutError("sensitive failure text"),
        "nested": {"wrapper": valid},
        "malformed": "invalid " + json.dumps(valid),
        "extra": [{**plan[0], "retire_ids": [first.id]}] if step == "plan" else {**draft, "id": first.id},
        "truncated": ModelResponse([{"type": "text", "text": json.dumps(valid)}], stop_reason="max_tokens"),
        "incomplete": ModelResponse([{"type": "text", "text": json.dumps(valid)}], is_complete=False),
    }
    responses = (failures[failure],) if step == "plan" else (plan, failures[failure])
    model = ConsolidationModel(*responses)
    before = memory_files(store)
    assert MemoryConsolidator(store, model).consolidate() == 0
    assert len(model.calls) == len(responses)
    assert memory_files(store) == before
    assert "sensitive failure text" not in capsys.readouterr().out


@pytest.mark.parametrize("stop_after", ["plan", "draft"])
def test_consolidation_stop_prevents_further_model_calls_and_writes(tmp_path, stop_after):
    store = MemoryStore(tmp_path)
    first, second, third, *_ = fill_store(store)
    before = memory_files(store)
    stop = Event()
    plan = [group("merge", first, second), group("refine", third)]
    draft = consolidation_draft("Merged")

    def finish_and_stop(_prompt):
        stop.set()
        return plan if stop_after == "plan" else draft

    responses = (finish_and_stop,) if stop_after == "plan" else (plan, finish_and_stop)
    model = ConsolidationModel(*responses)
    consolidator = MemoryConsolidator(store, model, should_stop=stop.is_set)
    assert consolidator.consolidate() == 0
    assert stop.is_set() and len(model.calls) == len(responses)
    assert memory_files(store) == before


def test_consolidation_commit_and_rollback(tmp_path, monkeypatch):
    store = MemoryStore(tmp_path)
    first, second, *untouched = fill_store(store)
    before = memory_files(store)
    plan, draft = [group("merge", first, second)], consolidation_draft("Merged")
    original = os.replace
    failed = False

    def fail_once(source, destination):
        nonlocal failed
        if Path(destination).name == "MEMORY.md" and not failed:
            failed = True
            raise OSError("simulated write failure")
        return original(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_once)
        assert MemoryConsolidator(store, ConsolidationModel(plan, draft)).consolidate() == 0
    assert failed and memory_files(store) == before
    assert MemoryConsolidator(store, ConsolidationModel(plan, draft)).consolidate() == 1
    merged = store.find_merge_result(first.id)
    assert set(store.snapshot()) == {merged, *untouched}
    assert merged.name == "Merged" and merged.filename in store.read_memory_index()


def test_central_memory_readers_wait_for_a_complete_consolidation(tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = AgentHome(tmp_path / "central")
    writer = MemoryStore(workspace / ".memory", storage=WorkspaceStorage(home, workspace))
    reader = MemoryStore(workspace / ".memory", storage=WorkspaceStorage(AgentHome(home.root), workspace))
    assert reader.list_memory_files() == [] and reader.read_memory_index() == ""
    assert reader.read_memory_file("old-note.md") is None and not home.root.exists()
    home.register(workspace)
    assert reader.list_memory_files() == [] and not reader.root.exists()

    old_note = writer.write_memory_file("Old note", "user", "old description", "old body")
    snapshot = reader.list_memory_files()
    writing, release = Event(), Event()
    original_replace = os.replace

    def hold_replacement(source, destination):
        if Path(destination).name == "merged.md":
            writing.set()
            assert release.wait(timeout=5)
        return original_replace(source, destination)

    def begin_read(operation, started):
        started.set()
        return operation()

    monkeypatch.setattr(os, "replace", hold_replacement)
    operations = (reader.list_memory_files, reader.read_memory_index, lambda: reader.read_memory_file(old_note.name))
    with ThreadPoolExecutor(max_workers=4) as pool:
        replace = pool.submit(writer.replace_memory_files, snapshot, [record("Merged")])
        try:
            assert writing.wait(timeout=5) and not old_note.exists()
            started = [Event() for _ in operations]
            reads = [pool.submit(begin_read, operation, event) for operation, event in zip(operations, started)]
            assert all(event.wait(timeout=5) for event in started)
            for read in reads:
                with pytest.raises(TimeoutError):
                    read.result(timeout=0.1)
        finally:
            release.set()
        assert replace.result(timeout=5)
        catalog, index, old_content = (read.result(timeout=5) for read in reads)
    assert [item["name"] for item in catalog] == ["Merged"]
    assert "[Merged](merged.md)" in index
    assert old_content is None
