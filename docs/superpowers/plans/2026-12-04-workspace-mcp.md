# 按工作区管理 MCP 扩展实施计划

> **实施方式** 按任务使用 `subagent-driven-development` 或 `executing-plans` 执行并维护任务清单。Git 提交遵循项目的单独授权约定。

**Goal** 保存每个工作区选中的内置 MCP 服务，并通过现有交互入口显式连接。

**Architecture** 工作区的保存清单是本地配置。当前连接继续由 `MCPManager` 管理并通过现有白名单注册工具。命令层分别报告工作区保存状态及当前会话连接状态。

**Tech Stack** Python 3.11+、现有 MCP 本地和 HTTP 适配器、JSON、pytest。

[首版设计](../specs/2026-12-04-session-resume-workspace-extensions-design.md) · [集中存储计划](2026-12-04-agent-home.md) · [会话续接计划](2026-12-04-conversation-sessions.md)

## 任务 1 · 保存服务选择与安全选项

**文件** `src/python_agent/mechanisms/mcp/preferences.py`（新增）、`src/python_agent/mechanisms/mcp/adapter.py`、`tests/mechanisms/test_mcp_preferences.py`（新增）。

- [x] 用临时目录测试保存、重新打开、按工作区隔离、更新及移除服务。另行测试非内置服务、任意外部服务参数、工作区绝对路径、越界相对路径和目录联接。保存只验证选项结构和工作区边界，连接时重新验证目录是否存在及其链接约束。测试损坏 JSON 和并发修改失败后的保全。

```python
def test_preferences_belong_to_one_workspace(tmp_path):
    from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
    from python_agent.mechanisms.mcp.preferences import MCPPreferences
    home = AgentHome(tmp_path / "home")
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    current = MCPPreferences(WorkspaceStorage(home, one))
    current.save("docs_local", "docs/api")
    reopened = MCPPreferences(WorkspaceStorage(home, one))
    assert [(item.name, item.directory) for item in reopened.list()] == [
        ("docs_local", "docs/api")
    ]
    assert MCPPreferences(WorkspaceStorage(home, two)).list() == []
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_mcp_preferences.py -q`。预期先因保存模块或接口缺失失败。
- [x] 实现 `SavedService(name: str, directory: str | None = None)` 和 `MCPPreferences(storage).list() / save(name, directory=None) / remove(name)`。清单位于对应工作区的 `extensions.json`，结构为 `{"schema_version": 1, "services": [{"name": "docs_local", "directory": "docs/api"}]}`。只接受 `MCPManager.MANUAL_TOOLS` 中的现有服务。目录选项仅属于 `docs_local`，复用现有目录规则中的校验逻辑。读取未知字段或损坏的清单时报告本地错误并保留原文件。写入使用工作区锁和集中计划里的原子 JSON 写入。删除不存在的保存项和只读列表不登记工作区。

```python
if name not in MCPManager.MANUAL_TOOLS:
    raise ValueError("仅支持项目已经接入的 MCP 服务")
if directory is not None and name != MCPManager.LOCAL_NAME:
    raise ValueError("只有 docs_local 支持文档目录")
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_mcp_preferences.py tests/mechanisms/test_mcp_docs.py -q`。预期全部通过，清单中只有服务名及合规的非敏感参数。

## 任务 2 · 接入交互命令及连接状态

**文件** `src/python_agent/commands.py`、`src/python_agent/bootstrap.py`、`src/python_agent/mechanisms/mcp/adapter.py`、`tests/integration/test_workspace_mcp.py`（新增）、`tests/integration/test_local_mcp.py`、`tests/integration/test_external_mcp.py`。

- [x] 用 FakeClient 和模拟 MCP 工厂验证 `/mcp save` 不打开进程或远端连接，且在下一个会话仍显示为已保存。用三个服务验证 `/mcp connect-saved` 中间一个失败时继续处理其余服务。检查 `/mcp disconnect` 只断开当前服务，`/mcp remove-saved` 只改配置，列表显示各自状态。运行正常模型轮次，确认成功连接的现有白名单工具可调用，已保存但尚未连接的工具未注册。

```python
with session:
    session.submit("/mcp save docs_local docs")
    assert "docs_local" in session.submit("/mcp list").text
    assert "docs_local" not in session.components.mcp.connected
    session.submit("/mcp connect-saved")
    assert "docs_local" in session.components.mcp.connected
    session.submit("/mcp disconnect docs_local")
    assert "docs_local" not in session.components.mcp.connected
    assert session.components.mcp_preferences.list()[0].name == "docs_local"
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_workspace_mcp.py -q`，预期新操作目前仅显示原命令帮助或状态缺失。
- [x] 在 `bootstrap.py` 将集中路径对应的 `MCPPreferences` 注入命令路由和测试所需组件。保存和移除走本地命令分支。`/mcp connect-saved` 与已有 `connect/disconnect` 共用连接执行和追踪上下文，逐项生成工具步骤并按清单固定顺序执行。每项捕获现有连接错误和超时，给出服务名及简明错误；用户中断应终止批处理。空清单提示先保存服务。凭据继续由 MCPManager 使用当前配置获取。

```python
outcomes = []
for item in self.mcp_preferences.list():
    result = self._run_mcp_action("connect", item.name, item.directory)
    outcomes.append((item.name, result.status, result.text or result.reason))
return self._format_mcp_outcomes(outcomes)
```

- [x] 从 MCPManager 的现有活跃状态派生已连接信息，在 `/mcp list` 显示可用列表、工作区选择及实时连接结果。列表查询不得启动服务。关闭会话继续调用当前 `mcp.close`；再次打开保存的会话仍由用户显式连接。更新 `/help` 和原有命令用法。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_workspace_mcp.py tests/integration/test_local_mcp.py tests/integration/test_external_mcp.py -q`。预期新用例及现有本地进程、远端适配、白名单、断线和凭据回归用例全部通过。

## 任务 3 · 用完整工作流验收并补交付记录

**文件** `README.md`、`docs/mechanisms/mcp.md`、`docs/mechanisms/centralized_storage.md`（新增）、`docs/mechanisms/conversation_sessions.md`（新增）、`docs/environment/README.md`、`examples/README.md`、`examples/centralized_storage.py`（新增）、`examples/conversation_sessions.py`（新增）、`examples/mcp_local.py`、`docs/progress/README.md` 及对应交付记录。

- [x] 用项目真实 CLI 和临时 `--agent-home` 测试全局与工作区列表、两段会话改名和续接、原文历史、已有追踪旧查询入口和仅状态工作区。持久化相关用例使用两个进程验证。MCP 用模拟服务验收，示例中使用已有本地模拟或文档服务。每个示例在 `TemporaryDirectory` 内运行，以模拟模型走真实组件。首版交付验收期间保留 `D:\.pyagent` 供本机正常使用，自动化用临时目录。
- [x] 在 README 和相应机制文档记录 `--sessions list`、 `rename-session`、所有其他已确认子操作与它们的默认范围。将已有 `--trace-history` 和 `--usage` 的路径说明更新到集中位置，补充只读历史、失败轮次和保存/连接的区别。环境文档写入确认后的启动配置及本机目录。进度索引按当时最新编号登记各项已验证工作的结果和待完成事项。
- [x] 运行以下离线交付命令。预期全量通过，结果不少于当前 384 项离线基线，新增行为以从实际入口通过的用例验收。冒烟命令会创建并使用单独的临时路径。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
.\.venv\Scripts\python.exe -m examples.centralized_storage
.\.venv\Scripts\python.exe -m examples.conversation_sessions
.\.venv\Scripts\python.exe -m examples.mcp_local
$agentSmokeDirectory = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('n')))
.\.venv\Scripts\python.exe -m python_agent --agent-home $agentSmokeDirectory.FullName --sessions list
```

- [x] 校验最终 Git diff 的改动范围。真实 MCP 或模型请求、Git 提交和本机 profile 的持久修改按项目授权分别处理。仅在交付验证成功后更新进度记录。
