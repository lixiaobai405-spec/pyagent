from dataclasses import replace
import json
import os
import re
import subprocess

import pytest

from conftest import FakeClient, response
from examples._support import FakeModel
from python_agent.cli import main, parser
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.infrastructure.workspace import Workspace
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.context import ContextManager
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.tasks import TaskService, TaskStore
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.mechanisms.usage import UsageStore
from python_agent.session import AgentSession
from python_agent.tools.files import FileTools
from python_agent.tools.repo_map import RepoMap


def test_live_cli_and_offline_queries_share_the_same_working_directory_state(tmp_path, monkeypatch, capsys):
    workspace = tmp_path / "project"
    workspace.mkdir()
    (workspace / "sample.txt").write_text("project data", encoding="utf-8")
    home = AgentHome(tmp_path / "central")
    memory = {"op": "create", "name": "Use Python", "type": "user", "scope": "persistent",
              "evidence": "Use Python in this project.",
              "description": "Project language preference", "body": "Use Python in this project."}
    client = FakeClient([
        response(tools=[("read", "read_file", {"path": "sample.txt"}),
                        ("task", "create_task", {"subject": "A new task"})]),
        response("offline task finished"), response(json.dumps([memory])),
    ])
    client.close = lambda: None
    monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=lambda _: client))
    monkeypatch.setenv("LLM_MODEL", "offline-test")
    monkeypatch.setenv("LLM_API_KEY", "offline-dummy")
    base_args = ["--agent-home", str(home.root), "--workspace", str(workspace),
                 "--env-file", str(tmp_path / "missing.env")]

    assert main([*base_args, "Work on the sample. Use Python in this project."]) == 0
    assert "offline task finished" in capsys.readouterr().out
    results = [block for message in client.calls[1]["messages"] if isinstance(message["content"], list)
               for block in message["content"] if block["type"] == "tool_result"]
    assert results[0]["content"] == "project data"
    task_id = json.loads(results[1]["content"])["id"]
    storage = WorkspaceStorage(home, workspace)
    workspace_data = home.directory(home.lookup(workspace))
    usage = UsageStore(workspace, storage=storage)
    records = usage.read()
    assert len(records) == 3 and len({row["turn_id"] for row in records}) == 1
    turn_id = records[0]["turn_id"]
    assert usage.path == workspace_data / "state" / "usage" / "requests.jsonl"
    trace = TraceStore(workspace, storage=storage)
    assert trace.recent() == [turn_id]
    assert (workspace_data / "state" / "traces" / f"{turn_id}.jsonl").is_file()
    store = MemoryStore(workspace / ".memory", storage=storage)
    assert store.index == workspace_data / "state" / "memory" / "MEMORY.md"
    assert "Use Python" in store.read_memory_index()
    task = TaskService(TaskStore(workspace, storage=storage)).load_task(task_id)
    assert task.status == "pending" and task.subject == "A new task"
    assert (workspace_data / "state" / "tasks" / f"{task_id}.json").is_file()
    for old in (".usage", ".traces", ".memory", ".tasks"):
        assert not (workspace / old).exists()

    assert main([*base_args, "--trace-history", turn_id]) == 0
    detail = capsys.readouterr().out
    assert "模型 3 次" in detail and "read_file" in detail
    assert main([*base_args, "--usage", "all"]) == 0
    assert "请求 3 次" in capsys.readouterr().out


def test_offline_and_read_only_operations_do_not_register_or_read_legacy_state(tmp_path, monkeypatch, capsys):
    workspace = tmp_path / "project"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    assert parser().parse_args([]).workspace is None
    assert parser().parse_args(["--workspace", "."]).workspace is not None
    home = AgentHome(tmp_path / "new-state")
    legacy = UsageStore(workspace)
    legacy.append({"invalid_if_read": True})
    trace = TraceStore(workspace)
    trace.append("a" * 32, [{"event": "run_start", "source": "user"}])

    def unexpected(*args, **kwargs):
        pytest.fail("offline query loaded model settings")

    monkeypatch.setattr(Settings, "load", unexpected)
    args = ["--agent-home", str(home.root)]
    assert main([*args, "--trace-history", "list"]) == 0
    assert "没有执行记录" in capsys.readouterr().out
    assert main([*args, "--usage", "all"]) == 0
    assert "请求 0 次" in capsys.readouterr().out
    storage = WorkspaceStorage(home, workspace)
    with AgentSession(Settings(workspace, model="offline"), client=FakeClient([]), storage=storage) as session:
        components = session.components
        assert components.tasks.list_tasks() == []
        assert components.worktrees.cwd_for_owner("agent") == workspace.resolve()
        assert components.memory_store.read_memory_index() == ""
        with pytest.raises(ValueError, match="subject"):
            components.tasks.create_task("")
        with pytest.raises(FileNotFoundError, match="not found"):
            components.tasks.load_task("task_deadbeef")
    assert not home.root.exists()


def test_pending_tasks_keep_their_ids_dependencies_and_project_cwd_across_instances(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = AgentHome(tmp_path / "central")
    service = TaskService(TaskStore(workspace, storage=WorkspaceStorage(home, workspace)))
    other = TaskService(TaskStore(workspace, storage=WorkspaceStorage(AgentHome(home.root), workspace)))
    with other.store.lock():
        assert other.list_tasks() == []
        before = service.create_task("first")
        after = service.create_task("second")
        service.update_task(after.id, [before.id])
        assert other.list_tasks() == []

    assert other.load_task(after.id).status == "pending"
    assert other.load_task(after.id).blockedBy == [before.id]
    assert other.claim_task(after.id).startswith("Blocked by:")
    assert other.claim_task(before.id).startswith("Claimed ")
    assert other.assignments["agent"]["cwd"] == workspace.resolve()
    assert not (workspace / ".tasks").exists()


def test_artifact_references_are_typed_workspace_scoped_and_read_in_chunks(tmp_path):
    home = AgentHome(tmp_path / "central")
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    storage = WorkspaceStorage(home, first)
    context = ContextManager(first, FakeModel(["summary"]), storage=storage)
    original = "示例\r\n" * 10000
    preview = context.outputs.persist_large("read-id", original)
    reference = re.search(r"Full output: (tool-result:[a-f0-9]{32})", preview)[1]
    assert str(home.root) not in preview
    reopened = ContextManager(first, FakeModel([]), storage=WorkspaceStorage(AgentHome(home.root), first))
    artifact_tool = next(tool for tool in reopened.tools() if tool.name == "read_artifact")
    selected, raw_receipt = artifact_tool.handler(reference=reference, offset=3, limit=20).rsplit("\n\nArchive range: ", 1)
    assert selected == original[3:23]
    assert json.loads(raw_receipt) == {"reference": reference, "start": 3, "end": 23,
                                      "total_chars": len(original), "next_offset": 23}
    assert reopened.read_artifact(reference) == original
    assert reopened.read_artifact(reference, limit=12001) == original[:12001]
    assert reopened.read_artifact(reference, offset=len(original)) == ""
    assert reference in reopened.outputs.preview("same-tool-id", preview, preview_chars=25)
    assert len(list(storage.read_dir("tool-results").iterdir())) == 1
    assert reopened.outputs.save("read-id", "separate tool result") != reference
    for invalid in ("../anything.txt", str(home.root), "other:" + "1" * 32, "tool-result:123"):
        with pytest.raises(ValueError, match="ID"):
            reopened.read_artifact(invalid)
    with pytest.raises(ValueError, match="limit"):
        reopened.read_artifact(reference, limit=0)
    with pytest.raises(ValueError, match="offset"):
        reopened.read_artifact(reference, offset=True)

    other = ContextManager(second, FakeModel([]), storage=WorkspaceStorage(home, second))
    with pytest.raises(ValueError, match="找不到"):
        other.read_artifact(reference)
    assert home.lookup(second) is None

    messages = [{"role": "user", "content": "archive fixture"}]
    compacted = context.compact(messages, "preserved request")[0]["content"]
    transcript = re.search(r"transcript:[a-f0-9]{32}", compacted)[0]
    assert [json.loads(line) for line in reopened.read_artifact(transcript).splitlines()] == messages
    assert storage.read_dir("transcripts").is_dir()
    assert not (first / ".transcripts").exists() and not (first / ".task_outputs").exists()


def test_artifact_read_rejects_links(tmp_path):
    storage = WorkspaceStorage(AgentHome(tmp_path / "central"), tmp_path)
    context = ContextManager(tmp_path, FakeModel([]), storage=storage)
    private = tmp_path / "private-file"
    private.write_text("unrelated data", encoding="utf-8")
    ident = "a" * 32
    link = storage.write_dir("tool-results") / f"{ident}.txt"
    try:
        os.link(private, link)
    except OSError:
        pytest.skip("hard links unavailable")
    with pytest.raises(ValueError, match="路径类型无效"):
        context.read_artifact(f"tool-result:{ident}")


def test_artifact_tail_and_search_cross_utf8_chunk_boundaries(tmp_path):
    storage = WorkspaceStorage(AgentHome(tmp_path / "central"), tmp_path)
    context = ContextManager(tmp_path, FakeModel([]), storage=storage)
    text = "a" * 11999 + "🐕词\r\n" + "end🐕词"
    reference = context.outputs.save("unicode", text)
    tool = next(tool for tool in context.tools() if tool.name == "read_artifact")
    assert tool.handler(reference) == text
    tail, raw = tool.handler(reference, tail=5).rsplit("\n\nArchive range: ", 1)
    assert tail == text[-5:]
    assert json.loads(raw)["start"] == len(text) - 5
    assert json.loads(raw)["next_offset"] is None
    first = json.loads(tool.handler(reference, query="🐕词", max_matches=1))
    match, = first["matches"]
    assert (match["start"], match["end"]) == (11999, 12001)
    second = json.loads(tool.handler(reference, query="🐕词", offset=first["next_offset"]))
    assert second["matches"][0]["start"] == len(text) - 2
    assert second["next_offset"] is None and second["total_chars"] == len(text)
    assert json.loads(tool.handler(reference, query="absent"))["matches"] == []
    with pytest.raises(ValueError, match="tail"):
        tool.handler(reference, tail=5, query="end")


@pytest.mark.parametrize("git_repo", [False, True])
def test_repository_tools_do_not_expose_central_data_inside_project(tmp_path, git_repo):
    if git_repo:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True)
    private = tmp_path / "user-data"
    private.mkdir()
    (private / "private_state.py").write_text("def private_state(): pass\n", encoding="utf-8")
    (tmp_path / "project.py").write_text("def project(): pass\n", encoding="utf-8")
    workspace = Workspace(tmp_path, excluded_root=private)
    files = FileTools(workspace)
    with pytest.raises(ValueError, match="数据目录"):
        files.read("user-data/private_state.py")
    with pytest.raises(ValueError, match="数据目录"):
        files.write("user-data/private_state.py", "new content")
    with pytest.raises(ValueError, match="数据目录"):
        files.edit("user-data/private_state.py", "private_state", "exposed")
    assert files.glob("**/*.py") == "project.py"
    assert files.glob("user-data/**") == "(no matches)"
    mapper = RepoMap(workspace)
    assert "project.py" in mapper.build() and "private_state" not in mapper.build()
    with pytest.raises(ValueError, match="数据目录"):
        mapper.build("user-data")


def test_project_file_paths_reject_links_in_and_out_of_data_directory(tmp_path):
    central = tmp_path / "user-data"
    central.mkdir()
    (central / "private.py").touch()
    (tmp_path / "project.py").touch()
    try:
        (tmp_path / "alias_to_private.py").symlink_to(central / "private.py")
        (central / "alias_to_project.py").symlink_to(tmp_path / "project.py")
    except OSError:
        pytest.skip("symbolic links unavailable")
    files = FileTools(Workspace(tmp_path, excluded_root=central))
    for path in ("alias_to_private.py", "user-data/alias_to_project.py"):
        with pytest.raises(ValueError, match="数据目录"):
            files.read(path)
    assert files.glob("**/*.py") == "project.py"
