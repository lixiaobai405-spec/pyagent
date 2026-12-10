import importlib.util
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.mechanisms.mcp.stdio import StdioMCPClient
from python_agent.session import AgentSession


pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None,
    reason="Requires the local project's optional MCP SDK",
)
TOOL = "mcp__docs_local__search_docs"
LIST_TOOL = "mcp__docs_local__list_docs"


def make_session(root, *responses):
    model = FakeModel(responses)
    return AgentSession(Settings(workspace=root, model="fake", enable_memory=False),
                        model=model, trace_enabled=True), model


def tool_result(model, number=-1):
    return next(block["content"] for message in model.calls[number]["messages"]
                if isinstance(message["content"], list) for block in message["content"]
                if block["type"] == "tool_result")


def running_process(pid):
    if os.name == "nt":
        import _winapi

        try:
            handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        except OSError as error:
            if error.winerror == 87:  # The exited PID no longer has a process object.
                return False
            raise
        try:
            return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def process_exits(pid, timeout=2):
    deadline = time.monotonic() + timeout
    while running_process(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not running_process(pid)


def watched_server(directory, monkeypatch, *, timeout=0.35, exit_trigger=None):
    directory.mkdir()
    marker = directory / "process.json"
    script = directory / "monitored_server.py"
    script.write_text(
        """
from pathlib import Path
import json
import os
import sys
import threading
import time
from python_agent.mechanisms.mcp.worker_lifetime import watch_windows_parent

watch_windows_parent()

from mcp.server import MCPServer
from pydantic import BaseModel

Path(sys.argv[1]).write_text(json.dumps({
    "pid": os.getpid(), "has_model_key": "LLM_API_KEY" in os.environ,
}), encoding="utf-8")
if len(sys.argv) > 2:
    def watch_exit():
        while not Path(sys.argv[2]).exists():
            time.sleep(0.02)
        os._exit(7)
    threading.Thread(target=watch_exit, daemon=True).start()

server = MCPServer("docs_local")

class SearchResult(BaseModel):
    matches: list[dict]

class ListResult(BaseModel):
    files: list[str]
    truncated: bool

@server.tool()
async def search_docs(query: str) -> SearchResult:
    if query == "timeout":
        time.sleep(30)  # Intentionally prevents graceful server shutdown.
    if query == "crash":
        os._exit(7)
    return SearchResult(matches=[])

@server.tool()
def list_docs() -> ListResult:
    return ListResult(files=[], truncated=False)

@server.tool()
def not_allowed() -> str:
    return "Never exported by the host"

server.run(transport="stdio")
""", encoding="utf-8",
    )
    monkeypatch.setenv("LLM_API_KEY", "fixture-value-not-a-real-key")
    def factory(root):
        args = ["-I", str(script), str(marker)]
        if exit_trigger is not None:
            args.append(str(exit_trigger))
        return StdioMCPClient(sys.executable, args, root, connect_timeout=8, call_timeout=timeout)
    return factory, marker


def test_manual_connect_list_and_search_with_production_server(tmp_path):
    docs = tmp_path / "Project Docs"
    docs.mkdir()
    (docs / "guide.md").write_text("# Guide\nSearch the exact NEEDLE here.\n", encoding="utf-8")
    (docs / "nested").mkdir()
    (docs / "nested" / "start.MD").write_text("Setup instructions", encoding="utf-8")
    (docs / ".hidden.md").write_text("private hidden fixture", encoding="utf-8")
    (docs / ".env").write_text("needle=fake", encoding="utf-8")
    (docs / "credentials.md").write_text("needle=fake", encoding="utf-8")
    (tmp_path / "outside.md").write_text("needle somewhere outside", encoding="utf-8")
    try:
        (docs / "linked.md").symlink_to(tmp_path / "outside.md")
    except (OSError, NotImplementedError):
        pass
    batch = tool_response(LIST_TOOL, {}, ident="list")
    batch.content.extend(tool_response(TOOL, {"query": "needle"}, ident="search").content)
    session, model = make_session(tmp_path, batch, "Found it")
    with session:
        assert not {TOOL, LIST_TOOL}.intersection(session.components.registry.names())
        assert session.submit("/mcp connect docs_local ../outside").status == "error"
        assert "未连接" in session.submit("/mcp list").text
        connect = session.submit('/mcp connect docs_local "Project Docs"')
        assert connect.status == "status" and "stdio" in connect.text
        assert TOOL in connect.text and LIST_TOOL in connect.text
        assert LIST_TOOL in session.submit("/mcp list").text
        assert model.calls == []
        connect_id = session.components.trace.latest_id
        assert "mcp_connect" in session.submit(f"/trace {connect_id} 01").text
        assert session.submit("Search local docs for needle").text == "Found it"
        results = model.calls[1]["messages"][-1]["content"]
        assert results[0]["tool_use_id"] == "list"
        assert json.loads(results[0]["content"]) == {"files": ["guide.md", "nested/start.MD"], "truncated": False}
        assert results[1]["tool_use_id"] == "search"
        assert json.loads(results[1]["content"]) == {"matches": [
            {"path": "guide.md", "line": 2, "snippet": "Search the exact NEEDLE here."}
        ]}
        assert len(model.calls) == 2 and {TOOL, LIST_TOOL}.issubset(
            tool["name"] for tool in model.calls[0]["tools"])
        assert f"{TOOL} | 完成" in session.submit("/trace").text
        assert f"{LIST_TOOL} | 完成" in session.submit("/trace").text
        assert "已断开" in session.submit("/mcp disconnect docs_local").text
        assert not {TOOL, LIST_TOOL}.intersection(session.components.registry.names())
        assert not {TOOL, LIST_TOOL}.intersection(session.components.permissions.mcp_policies)


def test_session_exit_reaps_process_and_keeps_model_credentials_in_parent(tmp_path, monkeypatch):
    factory, marker = watched_server(tmp_path / "docs", monkeypatch)
    session, _ = make_session(tmp_path)
    with session:
        session.components.mcp.local_factory = factory
        assert session.submit("/mcp connect docs_local").status == "status"
        child = json.loads(marker.read_text(encoding="utf-8"))
        assert running_process(child["pid"])
        assert not child["has_model_key"]
        assert "mcp__docs_local__not_allowed" not in session.components.registry.names()
    assert process_exits(child["pid"])
    assert not {TOOL, LIST_TOOL}.intersection(session.components.registry.names())


def test_pending_connect_does_not_start_a_process_after_session_close(tmp_path, monkeypatch):
    factory, marker = watched_server(tmp_path / "docs", monkeypatch)
    session, _ = make_session(tmp_path)
    manager = session.components.mcp
    manager.local_factory = factory
    entered, release = threading.Event(), threading.Event()
    connect = manager.connect_local

    def delayed_connect(directory):
        entered.set()
        assert release.wait(5)
        return connect(directory)

    monkeypatch.setattr(manager, "connect_local", delayed_connect)
    returned = []
    worker = threading.Thread(target=lambda: returned.append(session.submit("/mcp connect docs_local")))
    worker.start()
    try:
        assert entered.wait(5)
        session.close()
    finally:
        release.set()
        worker.join(timeout=5)
        session.close()
    assert not worker.is_alive()
    assert returned[0].status == "error" and "已关闭" in returned[0].reason
    assert not marker.exists() and TOOL not in session.components.registry.names()


def test_timeout_reaps_stuck_process_and_agent_continues(tmp_path, monkeypatch):
    factory, marker = watched_server(tmp_path / "docs", monkeypatch)
    batch = tool_response(TOOL, {"query": "timeout"})
    batch.content.extend(tool_response(LIST_TOOL, {}, ident="call-2").content)
    session, model = make_session(tmp_path, batch, "Recovered", "Still available")
    with session:
        session.components.console.reader = lambda _: pytest.fail("Removed tools must never request approval")
        home_factory = session.components.mcp.local_factory
        session.components.mcp.local_factory = factory
        assert session.submit("/mcp connect docs_local").status == "status"
        child = json.loads(marker.read_text(encoding="utf-8"))
        assert running_process(child["pid"])
        assert session.submit("Exercise timeout").text == "Recovered"
        assert "超时" in tool_result(model)
        results = model.calls[-1]["messages"][-1]["content"]
        assert results[1]["tool_use_id"] == "call-2" and results[1]["content"].startswith("Unknown tool:")
        assert f"{TOOL} | 超时" in session.submit("/trace --failed").text
        assert process_exits(child["pid"])
        assert not {TOOL, LIST_TOOL}.intersection(session.components.registry.names())
        assert "未连接" in session.submit("/mcp list").text
        assert session.submit("Continue chatting").text == "Still available"
        session.components.mcp.local_factory = home_factory
        assert session.submit("/mcp connect docs_local").status == "status"


def test_failed_connection_cleans_up_before_returning(tmp_path):
    directory = tmp_path / "docs"
    directory.mkdir()
    marker, script = directory / "pid.txt", directory / "unresponsive.py"
    script.write_text(
        "import os, sys, time\nfrom pathlib import Path\n"
        "from python_agent.mechanisms.mcp.worker_lifetime import watch_windows_parent\n"
        "watch_windows_parent()\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\ntime.sleep(30)\n",
        encoding="utf-8",
    )
    session, _ = make_session(tmp_path)
    with session:
        session.components.mcp.local_factory = lambda root: StdioMCPClient(
            sys.executable, ["-I", str(script), str(marker)], root, connect_timeout=1.0, call_timeout=0.5,
        )
        result = session.submit("/mcp connect docs_local")
        assert result.status == "error" and "超时" in result.reason
        assert "mcp_connect | 超时" in session.submit("/trace --failed").text
        assert process_exits(int(marker.read_text(encoding="utf-8")))
        assert TOOL not in session.components.registry.names()


def test_crash_removes_stale_tool_and_search_can_be_reconnected(tmp_path, monkeypatch):
    factory, marker = watched_server(tmp_path / "docs", monkeypatch, timeout=2)
    session, model = make_session(tmp_path, tool_response(TOOL, {"query": "crash"}), "Recovered")
    with session:
        original_factory = session.components.mcp.local_factory
        session.components.mcp.local_factory = factory
        assert session.submit("/mcp connect docs_local").status == "status"
        child = json.loads(marker.read_text(encoding="utf-8"))
        assert session.submit("Exercise worker exit").text == "Recovered"
        assert "通信中断" in tool_result(model)
        assert f"{TOOL} | 异常" in session.submit("/trace --failed").text
        assert process_exits(child["pid"])
        assert TOOL not in session.components.registry.names()
        session.components.mcp.local_factory = original_factory
        assert session.submit("/mcp connect docs_local").status == "status"


def test_idle_worker_exit_is_detected_before_the_next_model_request(tmp_path, monkeypatch):
    trigger = tmp_path / "exit-now"
    factory, marker = watched_server(tmp_path / "docs", monkeypatch, exit_trigger=trigger)
    session, model = make_session(tmp_path, "Still available")
    with session:
        original_factory = session.components.mcp.local_factory
        session.components.mcp.local_factory = factory
        assert session.submit("/mcp connect docs_local").status == "status"
        client = session.components.mcp.connected["docs_local"]
        child = json.loads(marker.read_text(encoding="utf-8"))
        trigger.touch()
        assert process_exits(child["pid"])
        deadline = time.monotonic() + 3
        while client.is_open and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not client.is_open
        assert session.submit("Continue after spontaneous exit").text == "Still available"
        assert TOOL not in {tool["name"] for tool in model.calls[0]["tools"]}
        assert "未连接" in session.submit("/mcp list").text
        session.components.mcp.local_factory = original_factory
        assert session.submit("/mcp connect docs_local").status == "status"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction regression")
def test_connect_rejects_windows_junction_within_the_workspace(tmp_path):
    import _winapi

    inside = tmp_path / "source"
    inside.mkdir()
    _winapi.CreateJunction(str(inside), str(tmp_path / "docs-link"))
    session, model = make_session(tmp_path)
    with session:
        result = session.submit("/mcp connect docs_local docs-link")
        assert result.status == "error" and "目录连接" in result.reason
        assert not model.calls and TOOL not in session.components.registry.names()


@pytest.mark.skipif(os.name != "nt", reason="Windows virtualenv launcher regression")
def test_worker_exits_when_the_windows_launcher_is_killed_without_a_job(tmp_path):
    marker = tmp_path / "child.json"
    script = tmp_path / "worker.py"
    script.write_text(
        "import os, sys, time, json\nfrom pathlib import Path\n"
        "from python_agent.mechanisms.mcp.worker_lifetime import watch_windows_parent\n"
        "watch_windows_parent()\n"
        "Path(sys.argv[1]).write_text(json.dumps([os.getpid(), os.getppid()]), encoding='utf-8')\n"
        "time.sleep(15)\n",
        encoding="utf-8",
    )
    launcher = subprocess.Popen([sys.executable, "-I", str(script), str(marker)],
                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic() + 5
        while not marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        worker, parent = json.loads(marker.read_text(encoding="utf-8"))
        if worker == launcher.pid:
            pytest.skip("This Python executable does not use a separate virtualenv launcher")
        assert parent == launcher.pid and running_process(worker)
        launcher.terminate()
        launcher.wait(timeout=5)
        assert process_exits(worker)
    finally:
        if launcher.poll() is None:
            launcher.terminate()
            launcher.wait(timeout=5)
