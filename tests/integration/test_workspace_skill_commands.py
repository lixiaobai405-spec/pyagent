from copy import deepcopy
import json
import subprocess
from threading import Event

from conftest import Evaluator, FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.session import AgentSession


REREAD = "Re-read SKILL.md before use."


def _skill(directory, name, label, body):
    path = directory / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {label}\n---\n{body}\n", encoding="utf-8")
    return path


def _session(project, client, *, storage=None, **options):
    settings = Settings(project, model="offline", enable_memory=False)
    return AgentSession(settings, client=client, storage=storage, trace_enabled=True, **options)


def _result(call, ident):
    return next(block["content"] for message in call["messages"] if isinstance(message["content"], list)
                for block in message["content"] if block.get("tool_use_id") == ident)


def test_skill_commands_are_local_and_project_preferences_survive_reopen(tmp_path):
    home = AgentHome(tmp_path / "home")
    project_a, project_b = tmp_path / "a", tmp_path / "b"
    a, b = WorkspaceStorage(home, project_a), WorkspaceStorage(home, project_b)
    _skill(project_a / ".pyagent" / "skills", "code-review", "Review A", "Project A body")
    _skill(project_a / "skills", "code-review", "Legacy A", "Legacy A body")
    _skill(project_b / "skills", "code-review", "Review B", "Project B body")
    _skill(home.root / "skills", "code-review", "Shared review", "Global body")

    client = FakeClient([response("First ordinary answer")])
    evaluator = Evaluator([])
    with _session(project_a, client, storage=a, evaluator=evaluator) as session:
        initial = session.submit("/skills list")
        assert initial.status == "status"
        assert "project:code-review · 已启用 · 默认" in initial.text
        assert "global:code-review · 已启用\n" in initial.text
        assert "builtin:code-review · 已启用\n" in initial.text
        assert session.submit("/skills reload").status == "status"
        assert session.submit("/skills enable global:code-review").status == "status"
        assert "状态未变" in session.submit("/skills enable global:code-review").text
        for args in ("", "list extra", "reload extra", "remove", "enable", "disable code-review",
                     "enable unknown:code-review", "disable global:missing", "disable project:code-review extra"):
            invalid = session.submit(f"/skills {args}")
            assert invalid.status == "error" and invalid.reason
        assert "/skills enable" in session.submit("/help").text
        assert home.entries() == [] and not home.registry_path.exists()
        assert client.calls == [] and session.components.trace.latest_id is None
        assert session.submit("First ordinary request").text == "First ordinary answer"
        assert "Review A" in client.calls[0]["system"] and "Legacy A" not in client.calls[0]["system"]
        before = deepcopy(session.history)
        usage = session.components.usage
        records, turn_id = usage.records(), usage.recorder.last_turn_id
        trace_id = session.components.trace.latest_id
        session.goal.set_goal("Existing goal", session.state.total_tokens)
        session.goal.consecutive_blocks = 1
        old_goal = deepcopy(session.goal.active)
        assert "已停用" in session.submit("/skills disable global:code-review").text
        assert "状态未变" in session.submit("/skills disable global:code-review").text
        assert session.submit("/skills disable project:code-review").status == "status"
        assert "builtin:code-review · 已启用 · 默认" in session.submit("/skills list").text
        assert len(client.calls) == 1 and session.history == before
        assert session.state.active_request == "First ordinary request" and session.state.total_tokens == 15
        assert usage.records() == records and usage.recorder.last_turn_id == turn_id
        assert session.components.trace.latest_id == trace_id
        assert session.goal.active == old_goal and session.goal.consecutive_blocks == 1 and evaluator.calls == []

    preference = home.directory(a.workspace_entry()) / "skill-preferences.json"
    assert json.loads(preference.read_text(encoding="utf-8")) == {
        "schema_version": 1, "disabled": ["global:code-review", "project:code-review"],
    }
    b_client = FakeClient([response(tools=[
        ("project", "load_skill", {"name": "code-review"}),
        ("global", "load_skill", {"name": "global:code-review"}),
    ]), response("B loaded its own skill and the shared skill")])
    with _session(project_b, b_client, storage=b) as session:
        assert "project:code-review · 已启用 · 默认" in session.submit("/skills list").text
        assert b.workspace_entry() is None
        assert session.submit("Read both versions").text.startswith("B loaded")
        assert "Project B body" in _result(b_client.calls[-1], "project")
        assert "Global body" in _result(b_client.calls[-1], "global")
    with _session(project_a, FakeClient([]), storage=a) as reopened:
        listing = reopened.submit("/skills list").text
        assert "project:code-review · 已停用" in listing and "global:code-review · 已停用" in listing
        assert "builtin:code-review · 已启用 · 默认" in listing
        assert "已启用" in reopened.submit("/skills enable global:code-review").text
        assert "global:code-review · 已启用 · 默认" in reopened.submit("/skills list").text


def test_managed_reload_refreshes_body_and_references_and_reports_fallback(tmp_path):
    home, project = AgentHome(tmp_path / "home"), tmp_path / "project"
    local = project / ".pyagent" / "skills"
    manifest = _skill(local, "review", "Local review", "Old review body")
    ref = manifest.parent / "references" / "checklist.md"
    ref.parent.mkdir()
    ref.write_text("Old checklist", encoding="utf-8")
    _skill(home.root / "skills", "review", "Shared review", "Fallback review body")
    store, entry = ConversationStore(home), home.register(project)
    meta = store.create(entry.id, None, ModelIdentity("anthropic", "service", "offline"))
    storage = WorkspaceStorage(home, project)
    client = FakeClient([
        response(tools=[("old", "load_skill", {"name": "review"})]), response("Read the old version"),
        response(tools=[("ref", "load_skill", {"name": "project:review", "path": "references/checklist.md"})]),
        response(tools=[("new", "load_skill", {"name": "review"})]), response("Read the refreshed version"),
        response(tools=[("fallback", "load_skill", {"name": "review"})]), response("Read the fallback"),
    ])
    with store.writer(entry.id, meta.id) as writer:
        with _session(project, client, storage=storage, managed_writer=writer) as session:
            assert session.submit("Load old skill").text == "Read the old version"
            assert "Old review body" in _result(client.calls[1], "old")
            ref.write_text("New checklist", encoding="utf-8")
            assert "更新：project:review" in session.submit("/skills reload").text
            _skill(local, "review", "Local review", "New review body")
            _skill(local, "added", "Valid addition", "New skill")
            _skill(home.root / "skills" / "engineering" / "review", "shared", "Shared addition", "New global skill")
            invalid = local / "bad" / "SKILL.md"
            invalid.parent.mkdir()
            invalid.write_text("---\nname: [\n---\n", encoding="utf-8")
            refreshed = session.submit("/skills reload")
            assert refreshed.status == "status"
            assert "新增：global:shared, project:added" in refreshed.text
            assert "更新：project:review" in refreshed.text
            assert "global:shared · 已启用 · 默认" in session.submit("/skills list").text
            assert "扫描或读取问题" in refreshed.text and str(invalid) in refreshed.text
            assert session.submit("Load new skill").text == "Read the refreshed version"
            assert REREAD in client.calls[2]["system"] and REREAD in client.calls[3]["system"]
            assert REREAD not in client.calls[4]["system"]
            assert "New checklist" in _result(client.calls[3], "ref")
            assert "New review body" in _result(client.calls[4], "new")
            assert "Old review body" in _result(client.calls[4], "old")

            manifest.unlink()
            removed = session.submit("/skills reload").text
            assert "移除：project:review" in removed
            assert "默认变化 · review · project:review → global:review" in removed
            assert session.submit("Load fallback").text == "Read the fallback"
            assert "project:review was removed" in client.calls[5]["system"]
            assert "Current default: global:review" in client.calls[5]["system"]
            assert REREAD not in client.calls[6]["system"]
            assert "Fallback review body" in _result(client.calls[6], "fallback")
            assert [row["question"] for row in store.history(entry.id, meta.id)] == [
                "Load old skill", "Load new skill", "Load fallback",
            ]

    _skill(local, "resumed", "Added while offline", "Startup skill body")
    resumed = FakeClient([response(tools=[("startup", "load_skill", {"name": "resumed"})]), response("Resumed")])
    with store.writer(entry.id, meta.id) as writer:
        with _session(project, resumed, storage=storage, managed_writer=writer) as session:
            assert "project:resumed · 已启用 · 默认" in session.submit("/skills list").text
            assert session.submit("Continue saved session").text == "Resumed"
            assert "Startup skill body" in _result(resumed.calls[1], "startup")
            assert "Old review body" in _result(resumed.calls[1], "old")


def test_skill_sources_depend_on_explicit_storage_binding(tmp_path, monkeypatch):
    project = tmp_path / "project"
    home = AgentHome(project / ".pyagent")
    _skill(home.root / "skills", "overlap", "Shared path skill", "Overlap body")
    _skill(project / "skills", "legacy", "Legacy project skill", "Legacy body")
    monkeypatch.setenv("PYAGENT_HOME", str(home.root))

    with _session(project, FakeClient([]), storage=WorkspaceStorage(home, project)) as session:
        listing = session.submit("/skills list").text
        assert "项目 .pyagent/skills 与全局技能目录重合，仅作为 global 来源。" in listing
        assert "global:overlap · 已启用 · 默认" in listing and "project:overlap" not in listing
        assert "project:legacy · 已启用 · 默认" in listing

    with _session(project, FakeClient([])) as session:
        listing = session.submit("/skills list").text
        assert "project:overlap · 已启用 · 默认" in listing and "global:" not in listing
        assert "已停用" in session.submit("/skills disable project:overlap").text
    assert home.entries() == []


class WorkerClient:
    def __init__(self, lead, temporary, teammate):
        self.lead, self.temporary, self.teammate = FakeClient(lead), FakeClient(temporary), FakeClient(teammate)
        self.messages = self
        self.in_flight = Event()
        self.release = Event()
        self.worker_finished = Event()

    def create(self, **kwargs):
        system = kwargs["system"]
        if system.startswith("You are a coding subagent"):
            return self.temporary.create(**kwargs)
        if system.startswith("You are 'reviewer'"):
            result = self.teammate.create(**kwargs)
            if len(self.teammate.calls) == 2:
                self.in_flight.set()
                assert self.release.wait(15), "test did not release the working teammate"
            if len(self.teammate.calls) == 4:
                self.worker_finished.set()
            return result
        return self.lead.create(**kwargs)


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, timeout=30)


def test_workers_share_workspace_skills_but_each_acknowledges_their_own_reads(tmp_path):
    home, project = AgentHome(tmp_path / "home"), tmp_path / "project"
    local = project / ".pyagent" / "skills"
    _skill(local, "review", "Startup review", "Old startup body")
    shared = _skill(home.root / "skills", "review", "Shared review", "Shared review body")
    _skill(home.root / "skills", "optional", "Optional skill", "Old optional body")
    guide = shared.parent / "references" / "guide.txt"
    guide.parent.mkdir()
    guide.write_text("Shared guide text", encoding="utf-8")
    (project / "file.txt").write_text("Startup file", encoding="utf-8")
    _git(project, "init", "-q")
    _git(project, "add", "file.txt")
    _git(project, "-c", "user.name=Offline Test", "-c", "user.email=offline@example.invalid",
         "commit", "-qm", "Test baseline")
    client = WorkerClient(lead=[
        response(tools=[("task-1", "task", {"description": "Check the startup skill"}),
                        ("lead-file", "read_file", {"path": "file.txt"})]),
        response(tools=[("lead-skill", "load_skill", {"name": "review"})]),
        response(tools=[("task-2", "task", {"description": "Check it in a new subagent"})]),
        response("Lead finished"),
    ], temporary=[
        response(tools=[("sub-skill", "load_skill", {"name": "review"}),
                        ("sub-file", "read_file", {"path": str(guide)}),
                        ("sub-guide", "load_skill", {"name": "global:review", "path": "references/guide.txt"})]),
        response("Temporary worker finished"), response("Second temporary worker finished"),
    ], teammate=[
        response(tools=[("team-old", "load_skill", {"name": "review"})]),
        response(tools=[("team-file", "read_file", {"path": "file.txt"}),
                        ("team-in-flight", "load_skill", {"name": "review"}),
                        ("optional-in-flight", "load_skill", {"name": "optional"}),
                        ("team-shell", "bash", {"command": "echo skill-test"})]),
        response(tools=[("team-new", "load_skill", {"name": "project:review"}),
                        ("optional-after", "load_skill", {"name": "global:optional"}),
                        ("team-guide", "load_skill", {"name": "global:review", "path": "references/guide.txt"})]),
        response("Teammate finished"),
    ])
    with _session(project, client, storage=WorkspaceStorage(home, project)) as session:
        tasks, worktrees, team = session.components.tasks, session.components.worktrees, session.components.teams
        for name, owner in (("lead-checkout", "agent"), ("team-checkout", "reviewer")):
            task = tasks.create_task(name)
            assert "created" in worktrees.create_worktree(name, task.id)
            checkout = project / ".worktrees" / name
            (checkout / "file.txt").write_text(f"File in {name}", encoding="utf-8")
            _skill(checkout / ".pyagent" / "skills", "review", "Wrong worktree description", "Wrong worktree body")
            if owner == "agent":
                assert tasks.claim_task(task.id).startswith("Claimed ")
            else:
                assert "spawned" in team.spawn_teammate(owner, "reviewer", "Read the startup skill", task.id)
                assert worktrees.cwd_for_owner(owner) == checkout

        try:
            assert client.in_flight.wait(10)
            assert "Old startup body" in _result(client.teammate.calls[1], "team-old")
            _skill(local, "review", "Startup review", "New startup body")
            assert "更新：project:review" in session.submit("/skills reload").text
            assert session.submit("/skills disable global:optional").status == "status"
            assert session.submit("Delegate and re-read").text == "Lead finished"
        finally:
            client.release.set()
        assert client.worker_finished.wait(10)

        lead, temporary, teammate = client.lead.calls, client.temporary.calls, client.teammate.calls
        for call in (*lead, *temporary, *teammate):
            assert "Startup review" in call["system"] and "Wrong worktree description" not in call["system"]
            schema = next(tool for tool in call["tools"] if tool["name"] == "load_skill")
            assert "path" in schema["input_schema"]["properties"]
        assert REREAD in lead[0]["system"] and REREAD in lead[1]["system"]
        assert REREAD not in lead[2]["system"]
        assert REREAD in temporary[0]["system"] and REREAD not in temporary[1]["system"]
        assert REREAD in temporary[2]["system"]
        assert REREAD not in teammate[1]["system"] and REREAD in teammate[2]["system"]
        assert REREAD not in teammate[3]["system"]
        assert _result(lead[1], "lead-file") == "File in lead-checkout"
        assert _result(teammate[2], "team-file") == "File in team-checkout"
        assert "Old startup body" in _result(teammate[2], "team-in-flight")
        assert "Old optional body" in _result(teammate[2], "optional-in-flight")
        assert "Skill is disabled: global:optional" in _result(teammate[3], "optional-after")
        assert _result(temporary[1], "sub-file") == "Permission denied: path is outside the workspace"
        assert "interactive shell approval is unavailable" in _result(teammate[2], "team-shell")
        assert _result(temporary[1], "sub-guide") == _result(teammate[3], "team-guide") == "Shared guide text"
        for call, ident in ((lead[2], "lead-skill"), (temporary[1], "sub-skill"), (teammate[3], "team-new")):
            assert "New startup body" in _result(call, ident)
