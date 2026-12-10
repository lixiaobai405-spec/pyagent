import json
import os
from threading import Event

import pytest

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.mechanisms.mcp.sdk import MCPConnectionError
from python_agent.session import AgentSession


DOC_TOOL = "mcp__docs_local__list_docs"


class SimulatedMCP:
    protocol_version = "test"

    def __init__(self, tool, *, error=None):
        self.tools = [{"name": tool}, {"name": "not_allowed"}]
        self.is_open = False
        self.is_closed = False
        self.tools_changed = Event()
        self.error = error
        self.calls = []

    def start(self):
        if self.error is not None:
            raise self.error
        self.is_open = True

    def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return '{"files": ["guide.md"]}'

    def refresh(self):
        self.tools_changed.clear()

    def close(self):
        self.is_open = False
        self.is_closed = True


@pytest.fixture
def storage(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return WorkspaceStorage(AgentHome(tmp_path / "home"), project)


def offline_session(storage, responses=(), **options):
    settings = Settings(storage.workspace, model="offline", enable_memory=False,
                        amap_maps_api_key="dummy-amap-key", context7_api_key="dummy-context-key")
    return AgentSession(settings, client=FakeClient(responses), storage=storage, trace_enabled=True, **options)


def test_saved_options_are_shared_without_restoring_connections(storage):
    directory = storage.workspace / "Project Docs"
    directory.mkdir()
    attempts = []
    server = SimulatedMCP("list_docs")

    def local_factory(path):
        attempts.append(path)
        return server

    with offline_session(storage) as session:
        session.components.mcp.local_factory = local_factory
        assert "已保存（当前工作区）\n无" in session.submit("/mcp list").text
        assert "当前工作区未保存" in session.submit("/mcp remove-saved docs_local").text
        assert "请先使用" in session.submit("/mcp connect-saved").text
        assert session.components.trace.latest_id is None and not storage.home.root.exists()
        assert "/mcp connect-saved" in session.submit("/help").text
        for bad in ("/mcp save amap_maps credential", "/mcp save custom https://example.invalid",
                    "/mcp save docs_local docs --api-key example", "/mcp save docs_local ../other"):
            assert session.submit(bad).status == "error"
        assert "已保存 docs_local" in session.submit('/mcp save docs_local "Project Docs"').text
        assert session.submit("/mcp save context7").status == "status"
        assert "已保存（当前工作区）\ndocs_local (Project Docs)\ncontext7\n" in session.submit("/mcp list").text
        assert "已连接（当前会话）\n无" in session.submit("/mcp list").text
        assert session.components.trace.latest_id is None
        assert attempts == [] and session.components.client.calls == []

    config = storage.home.directory(storage.workspace_entry()) / "extensions.json"
    data = config.read_text(encoding="utf-8")
    assert "dummy-amap-key" not in data and "dummy-context-key" not in data
    assert json.loads(data)["services"] == [{"name": "docs_local", "directory": "Project Docs"}, {"name": "context7"}]

    with offline_session(storage, [response(tools=[("docs", DOC_TOOL, {})]), response("找到了文档")]) as session:
        session.components.mcp.local_factory = local_factory
        assert "已保存（当前工作区）\ndocs_local (Project Docs)\ncontext7\n" in session.submit("/mcp list").text
        assert not session.components.mcp.connected and DOC_TOOL not in session.components.registry.names()
        assert session.submit("/mcp remove-saved context7").status == "status"
        assert "已连接 1 项，失败 0 项" in session.submit("/mcp connect-saved").text
        assert attempts == [directory]
        assert "docs_local 已连接" in session.submit("/mcp list").text
        assert "docs_local" in session.submit("/trace").text
        assert DOC_TOOL in session.components.registry.names()
        assert "mcp__docs_local__not_allowed" not in session.components.registry.names()
        assert session.submit("查阅文档").text == "找到了文档"
        assert server.calls == [("list_docs", {})]
        assert "已断开" in session.submit("/mcp disconnect docs_local").text
        assert DOC_TOOL not in session.components.registry.names()
        assert "docs_local (Project Docs)" in session.submit("/mcp list").text
        assert session.submit("/mcp connect-saved").status == "status"
        assert "已移除" in session.submit("/mcp remove-saved docs_local").text
        assert "已保存（当前工作区）\n无" in session.submit("/mcp list").text
        assert "docs_local 已连接" in session.submit("/mcp list").text
    assert server.is_closed


@pytest.mark.parametrize("failure", [TimeoutError("连接超时"), MCPConnectionError("服务暂时不可用")])
def test_connect_saved_reports_each_outcome_and_continues(storage, failure):
    (storage.workspace / "docs").mkdir()
    docs = SimulatedMCP("list_docs")
    failed = SimulatedMCP("microsoft_docs_search", error=failure)
    context = SimulatedMCP("query-docs")
    with offline_session(storage) as session:
        for service in ("docs_local", "microsoft_learn", "context7"):
            assert session.submit(f"/mcp save {service}").status == "status"
        manager = session.components.mcp
        manager.local_factory = lambda _root: docs
        manager.external_factories.update(microsoft_learn=lambda: failed, context7=lambda: context)
        batch = session.submit("/mcp connect-saved")
        assert batch.status == "error"
        assert "已连接 2 项，失败 1 项" in batch.text
        assert "docs_local 已连接" in batch.text
        assert f"microsoft_learn 连接失败 · {failure}" in batch.text
        assert "context7 已连接" in batch.text
        assert set(manager.connected) == {"docs_local", "context7"}
        assert failed.is_closed
        assert [item.name for item in session.components.mcp_preferences.list()] == [
            "docs_local", "microsoft_learn", "context7",
        ]
        for step, service in enumerate(("docs_local", "microsoft_learn", "context7"), start=1):
            trace = session.submit(f"/trace {session.components.trace.latest_id} {step}").text
            assert "mcp_connect" in trace and service in trace
        assert session.components.client.calls == []
    assert docs.is_closed and context.is_closed


def test_connect_saved_reuses_only_the_same_effective_docs_directory(storage):
    for name in ("docs", "guides"):
        (storage.workspace / name).mkdir()
    launched = []

    def local_factory(path):
        launched.append(path.name)
        return SimulatedMCP("list_docs")

    with offline_session(storage) as session:
        manager = session.components.mcp
        manager.local_factory = local_factory
        manager.external_factories["context7"] = lambda: SimulatedMCP("query-docs")
        assert session.submit("/mcp connect docs_local").status == "status"
        assert session.submit("/mcp save docs_local docs").status == "status"
        assert "已连接 1 项，失败 0 项" in session.submit("/mcp connect-saved").text
        assert launched == ["docs"]

        assert session.submit("/mcp save docs_local guides").status == "status"
        assert session.submit("/mcp save context7").status == "status"
        active = manager.connected["docs_local"]
        assert "切换目录前请先断开" in session.submit("/mcp connect docs_local guides").text
        result = session.submit("/mcp connect-saved")
        assert result.status == "error" and "已连接 1 项，失败 1 项" in result.text
        assert "docs_local 连接失败" in result.text and "/mcp disconnect docs_local" in result.text
        assert "context7 已连接" in result.text and manager.connected["docs_local"] is active
        assert launched == ["docs"]

        session.submit("/mcp disconnect docs_local")
        assert "已连接 2 项，失败 0 项" in session.submit("/mcp connect-saved").text
        assert active.is_closed and launched == ["docs", "guides"]


def test_interrupt_stops_batch_and_retries_cleanup_after_a_close_error(storage, monkeypatch):
    interrupted = SimulatedMCP("microsoft_docs_search", error=KeyboardInterrupt())
    with offline_session(storage) as session:
        for service in ("microsoft_learn", "context7"):
            session.submit(f"/mcp save {service}")
        manager = session.components.mcp
        manager.external_factories["microsoft_learn"] = lambda: interrupted
        manager.external_factories["context7"] = lambda: pytest.fail("batch continued after interrupt")
        original_close = interrupted.close

        def fail_close():
            monkeypatch.setattr(interrupted, "close", original_close)
            raise MCPConnectionError("关闭超时")

        monkeypatch.setattr(interrupted, "close", fail_close)
        with pytest.raises(KeyboardInterrupt):
            session.submit("/mcp connect-saved")
        assert not interrupted.is_closed
        assert "已连接（当前会话）\n无" in session.submit("/mcp list").text
        assert "mcp_connect | 已中断" in session.submit("/trace --failed").text
    assert interrupted.is_closed


def test_model_prompt_only_lists_registered_live_mcp_clients(storage, monkeypatch):
    held = SimulatedMCP("microsoft_docs_search")

    def interrupt_start():
        held.is_open = True
        held.tools_changed.set()
        raise KeyboardInterrupt()

    def fail_close():
        raise MCPConnectionError("关闭超时")

    with offline_session(storage, [response("完成")]) as session:
        manager = session.components.mcp
        manager.external_factories["microsoft_learn"] = lambda: held
        manager.external_factories["context7"] = lambda: SimulatedMCP("query-docs")
        with monkeypatch.context() as patch:
            patch.setattr(held, "start", interrupt_start)
            patch.setattr(held, "close", fail_close)
            with pytest.raises(KeyboardInterrupt):
                session.submit("/mcp connect microsoft_learn")
        assert manager.connected["microsoft_learn"] is held
        assert "Discovered" in manager.connect("docs")
        assert session.submit("/mcp connect context7").status == "status"
        assert session.submit("查看当前可用工具").text == "完成"
        system = session.components.client.calls[0]["system"]
        assert "Connected MCP servers: docs, context7" in system
        assert "microsoft_learn" not in system and held.tools_changed.is_set()
    assert held.is_closed


@pytest.mark.parametrize("stage", ["registry", "permissions"])
def test_interrupted_publication_rolls_back_attempted_tools(storage, monkeypatch, stage):
    server = SimulatedMCP("query-docs")
    server.tools.append({"name": "resolve-library-id"})
    with offline_session(storage) as session:
        components = session.components
        original_tools = components.registry.names()
        original_policies = dict(components.permissions.mcp_policies)
        components.mcp.external_factories["context7"] = lambda: server
        with monkeypatch.context() as patch:
            if stage == "registry":
                def partial_register(tools):
                    components.registry.register(tools[0])
                    raise KeyboardInterrupt()

                patch.setattr(components.registry, "register_many", partial_register)
            else:
                class InterruptPolicies(dict):
                    def update(self, *args, **kwargs):
                        super().update(*args, **kwargs)
                        raise KeyboardInterrupt()

                patch.setattr(components.permissions, "mcp_policies", InterruptPolicies(original_policies))
            with pytest.raises(KeyboardInterrupt):
                session.submit("/mcp connect context7")
            assert components.registry.names() == original_tools
            assert components.permissions.mcp_policies == original_policies
            assert server.is_closed and "context7" not in components.mcp.connected


def test_corrupt_preferences_still_show_live_status_and_cannot_reconnect(storage):
    with offline_session(storage) as session:
        session.submit("/mcp save context7")
        manager = session.components.mcp
        manager.external_factories["context7"] = lambda: SimulatedMCP("query-docs")
        assert session.submit("/mcp connect context7").status == "status"
        config = storage.home.directory(storage.workspace_entry()) / "extensions.json"
        config.write_text('{"key":"dummy-must-not-be-shown"}', encoding="utf-8")
        listing = session.submit("/mcp list")
        assert listing.status == "error" and "extensions.json" in listing.reason
        assert "已保存（当前工作区）\n无法读取" in listing.text
        assert "已连接（当前会话）\ncontext7 已连接" in listing.text
        latest = session.components.trace.latest_id
        for query in ("/mcp connect-saved", "/mcp save docs_local", "/mcp remove-saved context7"):
            assert "extensions.json" in session.submit(query).reason
        assert session.components.trace.latest_id == latest
        assert config.read_text(encoding="utf-8") == '{"key":"dummy-must-not-be-shown"}'


def test_listing_removes_tools_from_a_disconnected_client(storage):
    server = SimulatedMCP("query-docs")
    tool = "mcp__context7__query-docs"
    with offline_session(storage) as session:
        components = session.components
        components.mcp.external_factories["context7"] = lambda: server
        assert session.submit("/mcp save context7").status == "status"
        assert session.submit("/mcp connect context7").status == "status"
        assert tool in components.registry.names()
        server.close()
        listing = session.submit("/mcp list").text
        assert "已保存（当前工作区）\ncontext7\n" in listing
        assert "已连接（当前会话）\n无" in listing
        assert "context7" not in components.mcp.connected
        assert tool not in components.registry.names() and tool not in components.permissions.mcp_policies


def test_listing_refreshes_the_catalog_of_a_connected_client(storage):
    server = SimulatedMCP("query-docs")
    old_tool, new_tool = "mcp__context7__query-docs", "mcp__context7__resolve-library-id"
    with offline_session(storage) as session:
        components = session.components
        components.mcp.external_factories["context7"] = lambda: server
        assert session.submit("/mcp connect context7").status == "status"
        assert old_tool in components.registry.names()
        server.tools = [{"name": "resolve-library-id"}, {"name": "not_allowed"}]
        server.tools_changed.set()
        listing = session.submit("/mcp list").text
        assert not server.tools_changed.is_set()
        assert new_tool in listing and old_tool not in listing
        assert new_tool in components.registry.names() and old_tool not in components.registry.names()
        assert "mcp__context7__not_allowed" not in components.registry.names()


def test_saved_path_is_validated_at_connect_time(storage, tmp_path):
    with offline_session(storage) as session:
        session.components.mcp.local_factory = lambda _: pytest.fail("unsafe directory reached the MCP factory")
        assert session.submit("/mcp save docs_local guides").status == "status"
        assert "文档目录不存在" in session.submit("/mcp connect-saved").text
        target = tmp_path / "outside"
        target.mkdir()
        candidate = storage.workspace / "guides"
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(candidate))
        else:
            candidate.symlink_to(target, target_is_directory=True)
        assert "符号链接或目录连接" in session.submit("/mcp connect-saved").text
        assert "docs_local (guides)" in session.submit("/mcp list").text
        assert "已移除" in session.submit("/mcp remove-saved docs_local").text


@pytest.mark.parametrize("home_name", ["local-agent-state", ".agent-state"])
def test_docs_local_never_scans_visible_agent_home(tmp_path, home_name):
    docs = tmp_path / "docs"
    docs.mkdir()
    storage = WorkspaceStorage(AgentHome(docs / home_name), tmp_path)
    with offline_session(storage) as session:
        session.components.mcp.local_factory = lambda _: SimulatedMCP("list_docs")
        assert session.submit("/mcp save docs_local").status == "status"
        result = session.submit("/mcp connect-saved")
        if home_name.startswith("."):
            assert result.status == "status"
        else:
            assert result.status == "error" and "不能包含用户数据目录" in result.text


def test_managed_session_reopen_keeps_mcp_choices_but_reopens_no_connections(storage):
    (storage.workspace / "docs").mkdir()
    store = ConversationStore(storage.home)
    entry = storage.workspace_entry(create=True)
    meta = store.create(entry.id, "mcp example", ModelIdentity("anthropic", "service", "offline"))
    server = SimulatedMCP("list_docs")
    with store.writer(entry.id, meta.id) as writer:
        with offline_session(storage, [response("complete")], managed_writer=writer) as session:
            session.components.mcp.local_factory = lambda _: server
            assert session.submit("/mcp save docs_local").status == "status"
            assert session.submit("/mcp connect-saved").status == "status"
            assert session.submit("继续会话").text == "complete"
    assert server.is_closed
    with store.writer(entry.id, meta.id) as writer:
        with offline_session(storage, managed_writer=writer) as session:
            session.components.mcp.local_factory = lambda _: pytest.fail("session reopened a saved service")
            assert session.history[-1]["role"] == "assistant"
            listing = session.submit("/mcp list").text
            assert "已保存（当前工作区）\ndocs_local\n" in listing
            assert "已连接（当前会话）\n无" in listing
            assert not session.components.mcp.connected and DOC_TOOL not in session.components.registry.names()
    assert len(store.history(entry.id, meta.id)) == 1
