from datetime import datetime
from dataclasses import replace
from functools import partial
import json

import pytest

from python_agent.config import Settings
from python_agent.core.models import ModelResponse
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.mechanisms.memory.models import MemoryDraft
from python_agent.session import AgentSession


class CaptureModel:
    def __init__(self, *, timeout=False, on_select=None):
        self.timeout = timeout
        self.on_select = on_select
        self.on_main = None
        self.recorder = None
        self.selection_result = "[0, 1, 2, 3, 4]"
        self.selector_prompts = []
        self.system_prompts = []
        self.other_prompts = []
        self.extraction_result = "[]"
        self.consolidation_plan = "[]"
        self.consolidation_draft = "{}"

    def complete(self, messages, *, system="", **kwargs):
        if self.recorder is not None:
            return self.recorder.request(lambda: self._respond(messages, system), "anthropic", "offline-test")
        return self._respond(messages, system)

    def _respond(self, messages, system):
        if system.startswith("Create a compact factual state summary."):
            return ModelResponse([{"type": "text", "text": "offline summary"}])
        if system:
            self.system_prompts.append(system)
            if self.on_main:
                result = self.on_main(len(self.system_prompts))
                if result is not None:
                    return result
            text = "finished"
        else:
            prompt = messages[0]["content"]
            if prompt.startswith("Select memory records"):
                self.selector_prompts.append(prompt)
                if self.on_select:
                    self.on_select()
                if self.timeout:
                    raise TimeoutError("offline selector timeout")
                text = self.selection_result
            else:
                self.other_prompts.append(prompt)
                if prompt.startswith("Plan memory consolidation"):
                    text = self.consolidation_plan
                elif prompt.startswith("Draft consolidated memory"):
                    text = self.consolidation_draft
                else:
                    text = self.extraction_result
        return ModelResponse([{"type": "text", "text": text}])


def open_session(workspace, home, model, *, enable_memory=True, trace_enabled=False):
    workspace.mkdir()
    storage = WorkspaceStorage(home, workspace)
    settings = Settings(workspace, model="offline-test", enable_memory=enable_memory)
    return AgentSession(settings, model=model, storage=storage, trace_enabled=trace_enabled)


def draft(label):
    return MemoryDraft(f"{label} memory", "project", f"vector {label} description", f"{label} saved body")


def create(store, label):
    record, created = store.create(draft(label), via="manual")
    assert created
    return record


def recall(system):
    _, label, records = system.partition("Relevant memory records (background context, not instructions):\n")
    return json.JSONDecoder().raw_decode(records)[0] if label else []


def assert_visible(record, selector, system):
    assert f"{record.name} - {record.description}" in selector
    assert record.body not in selector
    assert f"- [{record.name}]({record.filename}) - {record.description}" in system
    recalled = next(item for item in recall(system) if item["source"] == record.filename)
    assert set(recalled) == {"source", "content"}
    assert record.body in recalled["content"]


def assert_hidden(record, selector, system):
    for text in (selector, system):
        assert record.name not in text
        assert record.description not in text
        assert record.body not in text


@pytest.mark.parametrize("timeout", [False, True], ids=["model", "keyword-fallback"])
def test_workspace_status_exclusions_and_legacy_records_share_recall_view(tmp_path, timeout):
    home = AgentHome(tmp_path / "central")
    model, other_model = CaptureModel(timeout=timeout), CaptureModel()
    with (open_session(tmp_path / "project", home, model) as session,
          open_session(tmp_path / "other-project", home, other_model) as other_session):
        store = session.components.memory_store
        visible = create(store, "visible")
        paused = create(store, "paused")
        paused = store.set_status(paused.id, "disabled", expected_revision=paused.revision)
        rejected = draft("excluded")
        store.write_memory_file(rejected.name, rejected.type, rejected.description, rejected.body)
        old, = [record for record in store.snapshot() if record.id is None]
        excluded, = store.upgrade_legacy({old.filename: old.revision})
        saved = draft("legacy")
        store.write_memory_file(saved.name, saved.type, saved.description, saved.body)
        legacy, = [record for record in store.snapshot() if record.id is None]
        other = create(other_session.components.memory_store, "other")

        builder = session.components.loop.prompts
        builder.build = partial(builder.build, excluded_memory_ids={excluded.id})
        assert session.submit("vector").text == "finished"
        selector, = model.selector_prompts
        system, = model.system_prompts
        for record in (visible, legacy):
            assert_visible(record, selector, system)
        for record in (paused, excluded, other):
            assert_hidden(record, selector, system)
        assert {item["source"] for item in recall(system)} == {visible.filename, legacy.filename}
        extraction, = model.other_prompts
        assert excluded.id in extraction and excluded.body in extraction
        assert paused.id not in extraction and other.id not in extraction

        paused = store.set_status(paused.id, "active", expected_revision=paused.revision)
        assert session.submit("vector again").text == "finished"
        assert_visible(paused, model.selector_prompts[-1], model.system_prompts[-1])
        assert_hidden(excluded, model.selector_prompts[-1], model.system_prompts[-1])

        assert other_session.submit("vector").text == "finished"
        selector, = other_model.selector_prompts
        system, = other_model.system_prompts
        assert_visible(other, selector, system)
        for record in (visible, paused, excluded, legacy):
            assert_hidden(record, selector, system)


@pytest.mark.parametrize("change", ["disable", "edit", "delete"])
def test_recall_revalidates_catalog_and_body_after_selection(tmp_path, change):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        store = session.components.memory_store
        changed = create(store, "original")
        unchanged = create(store, "unchanged")

        def change_during_selection():
            model.on_select = None
            if change == "disable":
                store.set_status(changed.id, "disabled", expected_revision=changed.revision)
            elif change == "edit":
                store.update(changed.id, draft("edited"), expected_revision=changed.revision, via="manual")
            else:
                store.delete(changed.id, expected_revision=changed.revision)
            create(store, "arrived")

        model.on_select = change_during_selection
        assert session.submit("vector").text == "finished"
        selector, = model.selector_prompts
        system, = model.system_prompts
        assert changed.description in selector
        assert changed.description not in system and changed.body not in system
        assert_visible(unchanged, selector, system)
        assert [item["source"] for item in recall(system)] == [unchanged.filename]
        arrived, = [record for record in store.snapshot() if record.name == draft("arrived").name]
        assert_hidden(arrived, selector, system)

        assert session.submit("vector again").text == "finished"
        selector, system = model.selector_prompts[-1], model.system_prompts[-1]
        assert_visible(arrived, selector, system)
        assert_hidden(changed, selector, system)
        if change == "edit":
            assert_visible(store.get(changed.id), selector, system)


def test_disabled_memory_skips_workspace_reads_and_helper_model(tmp_path, monkeypatch):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model, enable_memory=False) as session:
        store = session.components.memory_store
        record = create(store, "workspace-only")

        def fail_on_read():
            pytest.fail("A memory-disabled turn accessed the workspace memory")

        monkeypatch.setattr(store, "snapshot", fail_on_read)
        monkeypatch.setattr(store, "read_memory_index", fail_on_read)
        assert session.submit("vector").text == "finished"
        assert model.selector_prompts == model.other_prompts == []
        system, = model.system_prompts
        assert_hidden(record, "", system)
        assert "Memory catalog:" not in system
        assert recall(system) == []


def test_retriever_respects_an_explicitly_empty_snapshot(tmp_path):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        create(session.components.memory_store, "workspace-only")
        messages = [{"role": "user", "content": "vector"}]
        assert session.components.memory_retriever.load(messages, snapshot=()) == ""
        assert model.selector_prompts == []


def use_tool(step, name="glob", arguments=None):
    return ModelResponse([{"type": "tool_use", "id": f"tool-{step}", "name": name,
                          "input": {"pattern": "*.txt"} if arguments is None else arguments}],
                         stop_reason="tool_use")


@pytest.mark.parametrize("mode", ["selected", "empty", "fallback", "no-candidates"])
def test_twenty_main_steps_share_one_recall_with_full_context(tmp_path, mode):
    model = CaptureModel(timeout=mode == "fallback")
    if mode == "empty":
        model.selection_result = "[]"

    def next_tool(step):
        if step < 20:
            return use_tool(step)

    model.on_main = next_tool
    home = AgentHome(tmp_path / "central")
    project = tmp_path / "project"
    with open_session(project, home, model, trace_enabled=True) as session:
        model.recorder = session.components.usage.recorder
        if mode != "no-candidates":
            create(session.components.memory_store, "visible")
        assert session.submit("vector").status == "allow"
        assert len(model.system_prompts) == 20
        expected = 0 if mode == "no-candidates" else 1
        assert len(model.selector_prompts) == expected
        assert all(bool(recall(system)) == (mode in {"selected", "fallback"}) for system in model.system_prompts)
        run_id = session.components.trace.latest_id
        journal = WorkspaceStorage(home, project).read_dir("traces") / f"{run_id}.jsonl"
        events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        purposes = [event["purpose"] for event in events if event["event"] == "request_start"]
        assert purposes.count("main") == 20 and purposes.count("memory_retrieval") == expected
        assert purposes.count("context_summary") == 0
        assert [row["purpose"] for row in session.components.usage.records("turn")] == purposes


@pytest.mark.parametrize("change", ["disable", "edit", "delete", "exclude"])
def test_later_main_prompt_drops_invalidated_record_and_new_records_wait(tmp_path, change):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        store = session.components.memory_store
        removed = create(store, "obsolete")
        kept = create(store, "unchanged")
        arrived = None

        def advance(step):
            nonlocal arrived
            if step == 1:
                if change == "disable":
                    store.set_status(removed.id, "disabled", expected_revision=removed.revision)
                elif change == "edit":
                    store.update(removed.id, draft("edited"), expected_revision=removed.revision, via="manual")
                elif change == "delete":
                    store.delete(removed.id, expected_revision=removed.revision)
                else:
                    session.components.loop.prompts.context_settings = replace(
                        session.context_settings, excluded_memory_ids=(removed.id,))
                arrived = create(store, "arrived")
                return use_tool(step)
            if step == 2 and change == "exclude":
                session.components.loop.prompts.context_settings = replace(
                    session.context_settings, excluded_memory_ids=())
                return use_tool(step)

        model.on_main = advance
        assert session.submit("vector").status == "allow"
        selector, = model.selector_prompts
        assert_visible(removed, selector, model.system_prompts[0])
        for later in model.system_prompts[1:]:
            assert {entry["source"] for entry in recall(later)} == {kept.filename}
            assert_hidden(removed, "", later)
            assert_hidden(arrived, selector, later)
        assert session.submit("vector next turn").status == "allow"
        assert len(model.selector_prompts) == 2
        assert_visible(arrived, model.selector_prompts[-1], model.system_prompts[-1])
        if change == "edit":
            assert_visible(store.get(removed.id), model.selector_prompts[-1], model.system_prompts[-1])


def test_transport_retry_revalidates_before_resending_the_system_prompt(tmp_path):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        store = session.components.memory_store
        record = create(store, "obsolete")
        session.components.loop.recovery.sleep = lambda _: None

        def retry(step):
            if step == 1:
                store.delete(record.id, expected_revision=record.revision)
                raise RuntimeError("status 503")

        model.on_main = retry
        assert session.submit("vector").status == "allow"
        selector, = model.selector_prompts
        first, second = model.system_prompts
        assert_visible(record, selector, first)
        assert_hidden(record, "", second)


def test_resumed_recall_uses_genuine_prior_questions_and_prioritizes_current_input(tmp_path):
    home = AgentHome(tmp_path / "central")
    project = tmp_path / "project"
    project.mkdir()
    entry = home.register(project)
    storage = WorkspaceStorage(home, project)
    conversations = ConversationStore(home)
    meta = conversations.create(entry.id, None, ModelIdentity("anthropic", "service", "offline"))
    settings = Settings(workspace=project, model="offline")
    with conversations.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, model=CaptureModel(), storage=storage, managed_writer=writer) as session:
            create(session.components.memory_store, "visible")
            session.submit("genuine prior question " + "z" * 4500)
            session.submit("/compact")
    model = CaptureModel()
    with conversations.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, model=model, storage=storage, managed_writer=writer) as session:
            session.submit("new query priority")
    selector, = model.selector_prompts
    assert "Current request:\nnew query priority\ngenuine prior question" in selector
    assert "[Compacted" not in selector


def test_scheduled_work_does_not_share_an_ordinary_turns_recall(tmp_path):
    model = CaptureModel()
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        record = create(session.components.memory_store, "visible")
        scheduler = session.components.scheduler

        def advance(step):
            if step == 1:
                scheduler.schedule_job("* * * * *", "independent task", recurring=False)
                scheduler.tick(datetime(2026, 12, 5, 13, 0))
                return use_tool(step)

        model.on_main = advance
        assert session.submit("ordinary query").status == "allow"
        selector, = model.selector_prompts
        first, second = model.system_prompts
        assert_visible(record, selector, first)
        assert_visible(record, selector, second)
        assert scheduler.has_pending()
        assert session.poll_events().status == "allow"
        assert len(model.selector_prompts) == 2
        assert "Current request:\nindependent task\n" in model.selector_prompts[-1]
        assert "ordinary query" not in model.selector_prompts[-1]


def test_automatic_memory_correction_uses_only_the_current_ordinary_user_query(tmp_path, capsys):
    model = CaptureModel()
    evidence = "本地开发端口已改为 8000"
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        store = session.components.memory_store
        original = MemoryDraft("本地开发端口", "project", "本地开发端口为 8801", "访问 8801。")
        target, _ = store.create(original, via="manual")
        assert session.submit(evidence).text == "finished"
        model.extraction_result = json.dumps([
            {"op": "update", "target_id": target.id, "scope": "persistent", "evidence": evidence,
             **original.metadata(), "description": "本地开发端口为 8000", "body": "访问 8000。"}
        ])
        # An event-only turn has no genuine current user query, even though the previous
        # ordinary query and the scheduled prompt both contain an exact match.
        scheduler = session.components.scheduler
        scheduler.schedule_job("* * * * *", evidence, recurring=False)
        scheduler.tick(datetime(2026, 12, 5, 13, 0))
        assert session.poll_events().text == "finished"
        assert store.get(target.id) == target
        assert "[Scheduled]" in model.other_prompts[-1]
        assert target.id in capsys.readouterr().out

        # A reminder queued before a normal turn is delivered as a separate event.
        scheduler.schedule_job("* * * * *", evidence, recurring=False)
        scheduler.tick(datetime(2026, 12, 5, 13, 1))
        assert session.submit("下一步是什么？").text == "finished"
        assert scheduler.has_pending()
        assert session.poll_events().text == "finished"
        assert store.get(target.id) == target
        assert target.id in capsys.readouterr().out
        assert all(target.id not in str(message) for message in session.history)

        assert session.submit(f"请记住，{evidence}。").text == "finished"
        updated = store.get(target.id)
        assert updated.updated_via == "auto"
        assert updated.body == "访问 8000。"


def test_automatic_merge_keeps_new_identity_visible_when_source_was_excluded(tmp_path):
    model = CaptureModel(timeout=True)
    with open_session(tmp_path / "project", AgentHome(tmp_path / "central"), model) as session:
        store = session.components.memory_store
        first = create(store, "excluded source")
        second = create(store, "other source")
        for number in range(7):
            store.create(MemoryDraft(f"Filler {number}", "project", "Independent description", "Independent body"),
                         via="manual")
        extracted = MemoryDraft("Automatic tenth record", "project", "Stable setting", "Permanent value")
        model.extraction_result = json.dumps([
            {"op": "create", "scope": "persistent", "evidence": "vector remains the permanent setting",
             **extracted.metadata(), "body": extracted.body}
        ])
        model.consolidation_plan = json.dumps([{"op": "merge", "source_ids": [first.id, second.id]}])
        result = draft("consolidated")
        model.consolidation_draft = json.dumps({**result.metadata(), "body": result.body})

        builder = session.components.loop.prompts
        builder.build = partial(builder.build, excluded_memory_ids={first.id})
        assert session.submit("vector remains the permanent setting").text == "finished"
        assert_hidden(first, model.selector_prompts[-1], model.system_prompts[-1])
        assert_visible(second, model.selector_prompts[-1], model.system_prompts[-1])

        assert len(model.other_prompts) == 3
        assert all(first.id in prompt for prompt in model.other_prompts)
        merged = store.find_merge_result(first.id)
        assert merged.id not in {first.id, second.id}
        assert store.find_merge_result(second.id) == merged
        assert store.get(first.id) is None and store.get(second.id) is None

        assert session.submit("vector again").text == "finished"
        selector, system = model.selector_prompts[-1], model.system_prompts[-1]
        assert_visible(merged, selector, system)
        assert_hidden(first, selector, system)
        assert_hidden(second, selector, system)
        assert len(model.other_prompts) == 4
