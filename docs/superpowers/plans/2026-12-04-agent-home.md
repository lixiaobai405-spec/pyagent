# 工作区集中存储实施计划

> **实施方式** 按任务使用 `subagent-driven-development` 或 `executing-plans` 执行并维护任务清单。Git 提交遵循项目的单独授权约定。

**Goal** 为交互和离线查询建立相同的工作区数据位置，首版集中追踪、用量、记忆、任务和上下文产物。

**Architecture** 将代码工作区路径和用户数据路径作为独立输入。工作区目录登记、数据路径解析与模型配置分离。复用现有文件格式和跨进程锁。直接构造组件的调用方可以继续使用现有默认目录，正常 CLI 统一注入集中存储。

**Tech Stack** Python 3.11+、pathlib、JSON/JSONL、PowerShell 7、pytest。

[首版设计](../specs/2026-12-04-session-resume-workspace-extensions-design.md) · [集中存储决策](../../adr/0001-centralize-workspace-data.md)

## 任务 1 · 解析数据目录并登记工作区

**文件** `src/python_agent/infrastructure/agent_home.py`（新增）、`src/python_agent/cli.py`、`start.ps1`、`.gitignore`、`tests/mechanisms/test_agent_home.py`（新增）、`tests/integration/test_cli.py`。

- [x] 建立离线测试，覆盖只读解析、路径归一化、首次登记、重启同 ID、同名独立和并发登记。用 `subprocess.Popen` 和 `sys.executable` 验证两进程各登记一个工作区时文件中同时存在两条。目录用 `tmp_path`。

```python
from python_agent.infrastructure.agent_home import AgentHome

def test_lookup_does_not_create_home(tmp_path):
    root = tmp_path / "home"
    workspace = tmp_path / "repo"
    workspace.mkdir()
    home = AgentHome(root)
    assert home.lookup(workspace) is None
    assert not root.exists()
    first = home.register(workspace)
    second = AgentHome(root).register(workspace / ".")
    assert first.id == second.id
    assert first.root == workspace.resolve()
    assert home.directory(first) == root / "workspaces" / first.id
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_agent_home.py -q`。预期初次因尚无 `agent_home` 模块失败。
- [x] 定义 `WorkspaceEntry(id: str, root: Path, name: str | None)`，以及 `AgentHome.lookup(root)`、`register(root)`、`entries()`、`by_id(id)`、`rename(id, name)`、`directory(entry)`。使用 32 位十六进制 ID，按 `os.path.normcase(str(root.resolve()))` 比较路径。读取登记文件失败时给出可识别的本地错误并保留原文件。文件结构为 `{"schema_version": 1, "workspaces": [...]}`，逐条验证 ID、路径、名称及唯一性。目录名采用稳定 ID，拒绝穿越和重解析点。锁内读、校验、修改并原子替换清单。

```python
def register(self, root):
    root = Path(root).resolve()
    key = os.path.normcase(str(root))
    with file_lock(self.root / "workspaces.lock"):
        entries = self.entries()
        for entry in entries:
            if os.path.normcase(str(entry.root)) == key:
                return entry
        entry = WorkspaceEntry(uuid4().hex, root, None)
        self.write_entries([*entries, entry])
        return entry
```

`write_entries` 调用共享的 `atomic_json(path, value)`，通过同目录临时文件、`flush()`、`os.fsync()` 和 `os.replace()` 发布 JSON，失败清理临时文件。读取和帮助路径不持有会创建目录的锁。

- [x] 令 CLI 的 `--workspace` 默认值为 `None`。保留 `args.workspace is not None` 作为显式标志，再计算 `Path.cwd()` 回退工作目录。把 `--agent-home`、进程变量 `PYAGENT_HOME` 和便携安装缺省值 `Path.home() / ".pyagent"` 依次用于解析数据目录。该解析早于 `Settings.load`，不通过 dotenv 读取路径。

```python
def resolve_agent_home(explicit, environ):
    chosen = explicit or environ.get("PYAGENT_HOME")
    return AgentHome(Path(chosen).expanduser() if chosen else Path.home() / ".pyagent")
```

- [x] 检出源码时以项目根受 Git 忽略的 `.pyagent-path` 存储本机默认值 `D:\.pyagent`。路径优先级为 `--agent-home`、`PYAGENT_HOME`、源码路径文件、用户主目录。`start.ps1` 和本机 `pyagent` 都保留调用者工作目录及已有模型配置入口，通过 Python 解析默认值。两个入口启用 `-P`，防止工作区内同名模块遮挡安装包。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_agent_home.py tests/integration/test_cli.py -q`。预期全部通过，帮助和离线演示仍使用原入口。测试用临时环境变量和临时数据目录。

## 任务 2 · 接入工作区共享状态

**文件** `src/python_agent/bootstrap.py`、`src/python_agent/session.py`、`src/python_agent/cli.py`、`src/python_agent/mechanisms/trace/store.py`、`src/python_agent/mechanisms/usage/store.py`、`src/python_agent/mechanisms/memory/store.py`、`src/python_agent/mechanisms/tasks/store.py`、`tests/integration/test_centralized_state.py`（新增）、`tests/integration/test_usage_terminal.py`、`tests/integration/test_terminal_trace.py`。

- [x] 构建正常 CLI 路径与模拟模型配合的测试。一次用户请求触发文件读取、任务和模型用量。断言注册条目存在，产物写入对应 `state`，文件读取仍命中项目根。另写空工作区 `--trace-history list` 与 `--usage all` 测试，使 `Settings.load` 一旦被调用即失败，并断言工作区清单未创建。现有直接实例测试保留，并将通过真实 CLI 写入或离线查询的测试配置改为临时用户数据目录。

```python
def test_offline_usage_does_not_register_workspace(tmp_path, monkeypatch, capsys):
    from python_agent.cli import main
    from python_agent.config import Settings
    home = tmp_path / "home"
    workspace = tmp_path / "repo"
    workspace.mkdir()

    def unexpected(*args, **kwargs):
        pytest.fail("offline usage loaded model settings")

    monkeypatch.setattr(Settings, "load", unexpected)
    assert main(["--agent-home", str(home), "--workspace", str(workspace), "--usage", "all"]) == 0
    assert not (home / "workspaces.json").exists()
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_centralized_state.py -q`。预期集中状态测试失败，旧 CLI 缺少数据位置参数或仍从旧目录查询。
- [x] 提供 `WorkspaceStorage(home, workspace)`、`workspace_entry(create=False)`、`read_dir(kind)` 与 `write_dir(kind)`。`workspace_entry` 只在 `create=True` 时调用 `AgentHome.register`，供会话与 MCP 复用。`read_dir` 在工作区未登记时返回 `None`，读取方返回本来已有的空结果。合法 `kind` 映射到 `state/traces`、`state/usage`、`state/memory`、`state/tasks`、`artifacts/tool-results`、`artifacts/transcripts`；缺少目录按对应存储的空状态处理。集中布局禁止读旧目录。每个存储实例增加可选 `storage` 参数，旧调用保持现有构造签名和行为。

```python
# TraceStore 保存处先取得写目录，查询处使用只读路径。
def trace_write_directory(self):
    return self.storage.write_dir("traces") if self.storage else self.root

# 在 TraceStore.append 的第一行使用以下路径，保留已有的加锁追加代码。
path = self._path(run_id, root=self.trace_write_directory())
```

- [x] TraceStore 保留编号、字段筛选、脱敏、时间显示、锁和每轮文件。UsageStore 保留请求 ID、turn ID、schema 和多币种格式。记忆笔记与 `MEMORY.md` 使用同目录。任务的 `list/load` 在工作区未登记时直接返回空列表或任务缺失错误。任务创建先校验请求，再在开始写事务时定位或登记工作区。事务锁覆盖任务 ID 分配及状态的读改写。任务运行根留在 `TaskService` 与 `WorktreeService`。CLI 离线入口、核心组件和注入模型的验收入口调用相同的 `WorkspaceStorage`。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_centralized_state.py tests/integration/test_usage_terminal.py tests/integration/test_terminal_trace.py tests/mechanisms/test_tasks.py tests/mechanisms/test_worktrees.py -q`。预期通过且模拟追踪和用量能用相同 turn ID 查询。

## 任务 3 · 上下文产物隔离和受限读取

**文件** `src/python_agent/mechanisms/context/outputs.py`、`src/python_agent/mechanisms/context/budget.py`、`src/python_agent/mechanisms/context/compaction.py`、`src/python_agent/infrastructure/workspace.py`、`src/python_agent/tools/files.py`、`src/python_agent/tools/repo_map.py`、`src/python_agent/bootstrap.py`、`tests/mechanisms/test_context.py`、`tests/tools/test_repo_map.py`、`tests/integration/test_centralized_state.py`。

- [x] 测试保存一次长工具输出并在新实例中读取正确产物。测试错误 ID、其他工作区 ID、链接或不可用产物，以及中央数据目录处在项目内时的 `read_file`、`glob` 和 `repo_map` 排除行为。

```python
def test_workspace_resolve_rejects_agent_home(tmp_path):
    from python_agent.infrastructure.workspace import Workspace
    home = tmp_path / "private"
    home.mkdir()
    workspace = Workspace(tmp_path, excluded_root=home)
    assert workspace.resolve("src/main.py") == tmp_path / "src" / "main.py"
    with pytest.raises(ValueError, match="数据目录"):
        workspace.resolve("private/workspaces.json")
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/tools/test_repo_map.py tests/mechanisms/test_context.py tests/integration/test_centralized_state.py -q`，预期新隔离和产物用例先失败。
- [x] 给 `ContextManager` 注入集中产物存储，受限查询只接受 `tool-result:<32-hex>` 或 `transcript:<32-hex>`。保存后使用该标识替换绝对路径引用。读取时通过标识类型和当前 `WorkspaceStorage` 解析位置，再检查解析结果位于允许目录，拒绝链接，按字符上限返回。

```python
match = re.fullmatch(r"(tool-result|transcript):([a-f0-9]{32})", reference)
if match is None:
    raise ValueError("无效的工作区产物 ID")
kind, artifact_id = match.groups()
# 通过当前工作区只读的固定目录与文件扩展名定位产物。
```

- [x] 在 `ContextBudget` 的预览、早期工具结果和归档标记中共用引用的生成及解析。`ContextManager.tools()` 注册限定当前工作区的只读产物入口。普通文件工具的读取、写入和改写走 `Workspace.resolve`。glob 和 repo map 对命中路径使用同样的目录排除判断，回退遍历在该目录前裁剪。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/tools/test_tools.py tests/tools/test_repo_map.py tests/mechanisms/test_context.py tests/integration/test_centralized_state.py -q`。预期工具调用保持配对，中央文件只通过当前工作区的产物入口读取。
