import json
import shutil
import subprocess

import pytest

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.infrastructure.workspace import Workspace
from python_agent.session import AgentSession
from python_agent.tools import search


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_literal_file_search_uses_effective_cwd_and_utf8_line_numbers(tmp_path):
    write(tmp_path, "Outside.java", "查找.*\n")
    write(tmp_path, "project/src/Owner.java", "first\n查找.*\n查找Any\n查找.* twice\n")
    write(tmp_path, "project/src/Owner.txt", "查找.*\n")
    text = search.TextSearch(Workspace(tmp_path), lambda: tmp_path / "project")
    expected = "src/Owner.java:2:查找.*\nsrc/Owner.java:4:查找.* twice"
    assert text.search("查找.*", "src", "*.java") == expected
    assert text.search("查找.*", "src/Owner.java") == expected
    assert text.search("absent") == "(no matches)"
    assert text.search("查找", "../Outside.java") == f"{(tmp_path / 'Outside.java').as_posix()}:1:查找.*"
    assert f"{(tmp_path / 'Outside.java').as_posix()}:1:查找.*" in text.search("查找", str(tmp_path))
    with pytest.raises(ValueError, match="accessible regular file or directory"):
        text.search("查找", "missing")


@pytest.mark.skipif(not shutil.which("git"), reason="Git is required for ignore rules")
def test_git_search_sees_local_changes_and_applies_git_and_host_filters(tmp_path):
    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, check=True).stdout

    git("init", "-q")
    write(tmp_path, ".gitignore", "ignored*.java\n")
    write(tmp_path, "src/ignoredTracked.java", "old\n")
    git("add", "-f", "--", "src/ignoredTracked.java")
    write(tmp_path, "src/ignoredTracked.java", "first\nneedle\n")
    write(tmp_path, "src/[Draft].java", "needle\n")
    write(tmp_path, "src/ignoredNew.java", "needle\n")
    write(tmp_path, "src/.env.local", "needle\n")
    write(tmp_path, "src/credentials.json", "needle\n")
    write(tmp_path, "src/target/Generated.java", "needle\n")
    write(tmp_path, "src/agent-data/Internal.java", "needle\n")
    (tmp_path / "src/binary.java").write_bytes(b"binary\0needle")
    text = search.TextSearch(Workspace(tmp_path, excluded_root=tmp_path / "src/agent-data"))
    before = git("status", "--porcelain")
    assert set(text.search("needle", "src").splitlines()) == {
        "src/ignoredTracked.java:2:needle", "src/[Draft].java:1:needle",
    }
    assert text.search("needle", "src/[Draft].java") == "src/[Draft].java:1:needle"
    assert text.search("needle", "src/ignoredNew.java") == "(no matches)"
    assert git("status", "--porcelain") == before


def test_search_skips_links_and_cannot_enter_linked_scope(tmp_path):
    root = tmp_path / "project"
    write(root, "Local.java", "needle\n")
    outside = write(tmp_path, "outside/Secret.java", "needle\n")
    try:
        (root / "Link.java").symlink_to(outside)
        (root / "linked").symlink_to(outside.parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("This environment cannot create symlinks")
    text = search.TextSearch(Workspace(root))
    assert text.search("needle") == "Local.java:1:needle"
    with pytest.raises(ValueError, match="accessible regular file or directory"):
        text.search("needle", "linked")


def test_search_flags_hit_output_and_scan_limits(tmp_path, monkeypatch):
    write(tmp_path, "Owner.java", "needle\nneedle\n")
    text = search.TextSearch(Workspace(tmp_path))
    assert text.search("needle", limit=1) == f"Owner.java:1:needle\n{search.TRUNCATED}"
    monkeypatch.setattr(search, "MAX_OUTPUT_CHARS", len(search.TRUNCATED) + 1)
    assert text.search("needle") == search.TRUNCATED
    monkeypatch.setattr(search, "MAX_FILE_BYTES", 5)
    assert text.search("absent") == search.TRUNCATED
    monkeypatch.setattr(search, "MAX_CANDIDATES", 0)
    assert text.search("absent") == search.TRUNCATED


def test_registered_search_returns_locations_without_shell_approval(tmp_path):
    write(tmp_path, "src/Owner.java", "first line\nfindByLastNameStartingWith\n")
    storage = WorkspaceStorage(AgentHome(tmp_path / "agent-data"), tmp_path)
    client = FakeClient([
        response(tools=[("find", "search_text", {"query": "findByLastNameStartingWith", "path": "src"})]),
        response("done"),
    ])
    settings = Settings(workspace=tmp_path, model="offline-test", enable_memory=False)
    with AgentSession(settings, client=client, trace_enabled=True, storage=storage) as session:
        session.components.console.reader = lambda _: pytest.fail("search_text requested approval")
        assert session.submit("Find the owner lookup").status == "allow"
        assert any(tool["name"] == "search_text" for tool in client.calls[0]["tools"])
        result = session.history[2]["content"][0]
        assert result["tool_use_id"] == "find"
        assert result["content"] == "src/Owner.java:2:findByLastNameStartingWith"
        trace = storage.read_dir("traces") / f"{session.components.trace.latest_id}.jsonl"
        events = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    assert not any(event["event"] in {"approval", "process_start"} for event in events)
    assert [(event["tool"], event["target"]) for event in events if event["event"] == "tool_start"] == [
        ("search_text", "src"),
    ]
