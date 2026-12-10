# `/project` 项目概览实施计划

> 按任务逐步实施并验证，每个完成项在此勾选。项目源文件、测试和验收以 [正式设计](../specs/2026-12-05-project-overview-command-design.md) 为准。

**目标**　提供一次本地采集、可显式刷新的项目概览，供终端和当前会话后续请求共同使用。

**架构**　Git 状态解析和概览资料采集独立于 Agent 主循环。`CommandRouter` 更新当前会话的概览状态，`PromptBuilder` 通过与文件工具一致的工作目录解析器读取有效版本。已纳入资料和 Git 状态在运行会话内比较。

**技术栈**　Python 3.11+、`subprocess`、`pathlib`、`tomllib`、`json`、Git porcelain 状态格式、pytest、现有 `Workspace` 和 `RepoMap`。

## 文件分工

| 文件 | 职责 |
| --- | --- |
| `src/python_agent/mechanisms/project_git.py` | 固定参数调用 Git，解析分支、提交、路径和两个状态位。 |
| `src/python_agent/mechanisms/project_overview.py` | 采集资料、构建四段输出、比较两次采集。 |
| `src/python_agent/tools/repo_map.py` | 复用 Python 定义和行号解析，允许概览使用已校验的文件读取。 |
| `src/python_agent/core/models.py` | 会话实例持有概览快照接口和有效状态。 |
| `src/python_agent/bootstrap.py`、`commands.py`、`core/prompts.py` | 共用工作目录解析器，接入命令和模型背景。 |
| `tests/mechanisms/test_project_overview.py` | 验证本地目录、Git 状态、有界采集、比较与错误降级。 |
| `tests/integration/test_project_overview_command.py` | 验证经过正式会话入口的刷新、续接和上下文行为。 |
| `docs/mechanisms/project_overview.md`、`examples/project_overview.py` | 发布使用说明和可重复运行的离线示例。 |

### 任务 1 · 读取范围内的 Git 状态

- [x] 在 `tests/mechanisms/test_project_overview.py` 加入以下解析用例。为非 Git 目录、Git 不可用、分离头指针和首次提交前的仓库各补一个固定输入用例。

```python
from python_agent.mechanisms.project_git import parse_git_status


def test_git_status_keeps_index_and_worktree_status():
    raw = (
        b"# branch.oid 1234567890123456789012345678901234567890\0"
        b"# branch.head main\0"
        b"1 MM N... 100644 100644 100644 abc def services/api/main.py\0"
        b"? services/api/test draft.py\0"
    )
    snapshot = parse_git_status(raw, prefix="services/api/")
    assert snapshot.branch == "main"
    assert snapshot.head == "1234567890123456789012345678901234567890"
    assert snapshot.paths == {"main.py": ("M", "M"), "test draft.py": ("?", "?")}
```

- [x] 在项目根运行下方命令。首次执行因新模块尚未创建而失败，任务完成后通过。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_project_overview.py -k git
```

- [x] 新建 `project_git.py`。定义 `GitSnapshot(branch, head, paths)`、`parse_git_status(data: bytes, prefix: str)` 和 `read_git_status(root, workspace)`。`read_git_status` 返回含 `state`、`snapshot` 和 `diagnostic` 的 `GitRead`。`state` 取 `ok`、`not_git` 或 `unavailable`，其他字段为空或携带对应数据。使用 `git rev-parse --show-toplevel --show-prefix` 验证实际工作树并得到仓库相对子目录前缀。状态读取固定为以下命令，使用解析后的扫描目录为 `cwd`。按前缀将仓库相对路径转换成扫描目录相对路径。解析 porcelain v2 的 `1`、`u`、`?` 记录，保留原始两列状态。用 `--no-renames` 以创建和删除路径显示移动，避免从扫描目录外引入源路径。

```text
git --no-optional-locks -c core.fsmonitor=false status --porcelain=v2 --branch -z --no-renames --untracked-files=all --ignore-submodules=dirty -- .
```

- [x] 在 `subprocess` 边界复用 `repo_map` 的 Git 环境清理规则和目录过滤。保留二进制输出直至按 NUL 切记录，过滤已忽略路径、中央用户数据、敏感配置及越界项目。正常分支、分离头和未提交分支各自保留可获取的元数据。用临时 Git 仓库验证子目录路径、一个路径有 `MM`、未跟踪空格路径和无远程查询。

阶段结果：Git 与代码库地图共 27 项定向回归通过。补充验证内容筛选器禁用、已确认的暂存状态保留、工作树位置校验及子模块提交显示。

### 任务 2 · 采集与比较项目概览

- [x] 在 `tests/mechanisms/test_project_overview.py` 建立临时多模块夹具。根目录只写 README 和 `AGENTS.md`，在 `apps/web/package.json`、`services/api/pyproject.toml` 提供启动和测试入口。断言四段标题、来源路径、两个模块、非 Git 状态和秘密占位文本缺席。在同一文件长度不变的情况下改写 README，断言比较段报告该资料的变化。

```python
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.project_overview import ProjectOverviewReader, compare_overviews


def test_repeated_overview_detects_same_length_doc_edit(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# Project\nPurpose: before\n", encoding="utf-8")
    reader = ProjectOverviewReader(Workspace(tmp_path))
    first = reader.scan(tmp_path)
    readme.write_text("# Project\nPurpose: after!\n", encoding="utf-8")
    latest = reader.scan(tmp_path)
    assert "after!" in latest.text
    assert any("README.md" in line for line in compare_overviews(first, latest))
```

- [x] 新建 `project_overview.py`，定义 `ProjectOverviewReader(workspace).scan(root)`、`ProjectOverview` 和 `compare_overviews(previous, current)`。`ProjectOverview` 包含解析后的 `root`、采集时间、四段格式化 `text`、Git 结果及资料观察项。资料项记录相对路径、内容指纹及读取状态；整次采集失败时抛出 `ProjectOverviewError`，带可显示的简短原因。
- [x] 先枚举根部的 `README`、`AGENTS.md` 和已知清单，再由根资料及 `apps/`、`packages/`、`services/` 定位直接子模块的同类清单。采用确定顺序和有界候选集。读取普通文本并验证路径归属和链接边界。对每份选定资料最多读取 64 KiB，默认最多纳入 16 份文本。用 `tomllib` 和 `json` 解析 `pyproject.toml`、`package.json` 等支持结构化提取的配置，其余已识别清单显示语言或验证入口的证据路径。构建或测试命令须能回查到资料或脚本字段。
- [x] 在 6,000 字符的默认概览预算内优先保留四个段落、关键入口、验证方式和 Git 概况。`RepoMap` 获取一部分预算，普通目录照常报告文件和资料。超限、人为过滤或局部读取失败时显示相应摘要。部分采集成功时返回新结果。
- [x] `compare_overviews` 只比较同一目录下的两份成功采集。比较资料内容指纹、分支、提交及路径的双状态。只在能确认原路径已不存在时标记删除；单侧读取失败或超限时显示比较范围。为「连续写同一未暂存源码路径」和「提交后当前状态干净但 HEAD 更新」补回归用例。执行本文件全量测试，预期全部通过。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_project_overview.py
```

阶段结果：项目概览与代码库地图共 38 项定向回归通过。补充验证长路径识别、清单脚本入口显示、Python 文件读取时的链接替换和全量失败后恢复。

### 任务 3 · 接入交互会话和模型上下文

- [x] 新建 `tests/integration/test_project_overview_command.py`，使用现有测试模型，经过 `AgentSession.submit()` 验证入口和已刷新正文。追加续接用例验证新建的 `SessionState` 并未携带上一终端的有效概览，聊天仍按原提交点续接。

```python
from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.session import AgentSession


def test_overview_is_local_and_next_request_uses_latest_text(tmp_path):
    readme = tmp_path / "README.md"
    client = FakeClient([response("已收到")])
    settings = Settings(tmp_path, model="offline", enable_memory=False)
    with AgentSession(settings, client=client) as session:
        readme.write_text("# Old_Overview_Marker\n", encoding="utf-8")
        session.submit("/project")
        readme.write_text("# New_Overview_Marker\n", encoding="utf-8")
        assert "README.md" in session.submit("/project").text
        assert not client.calls
        session.submit("继续开发")
    prompt = client.calls[0]["system"]
    assert "New_Overview_Marker" in prompt
    assert "Old_Overview_Marker" not in prompt
```

- [x] 在 `SessionState` 建立默认独立的 `ProjectOverviewState`。该状态持有 `last_successful` 和当前是否有效，提供 `accept(overview)`、`invalidate()`、`current_for(root)`。核心层通过目录与正文接口访问概览。命令层按目录比较，再调用 `accept` 发布新快照。完全失败清除有效标记，保留同一目录可比的上次成功结果。`current_for` 遇到实际目录变化或不可用时使旧概览失效。字段位于 `messages` 之外，续接构造一份新概览状态。
- [x] 在 `bootstrap.py` 抽出主 Agent 的 `cwd_for_owner("agent")` 解析器，并同时传给现有主文件工具、概览命令和提示词组装。`CommandRouter.handle()` 优先识别 `/project`，返回 `TurnResult(text, "status")`。接收多余参数时返回本地用法。扫描成功时终端展示新概览和同目录比较结果，失败时调用 `invalidate()` 并给出原因。`/help` 增加命令说明。
- [x] `PromptBuilder.build()` 在当前存在有效概览时校验目录并加入单独的背景段落。该段引用当前有界概览，向模型说明它是项目证据。现有普通聊天、目标和命令路由沿用各自的入口。补测压缩后继续使用新概览、用户切换工作树后旧概览失效，以及全量刷新失败后的下轮提示词。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_project_overview_command.py tests/integration/test_managed_session.py tests/mechanisms/test_worktrees.py tests/tools/test_repo_map.py
```

阶段结果：交互命令、普通会话、续接、运行时、CLI、工作树、Git 采集和代码库地图共 114 项阶段回归通过。补充实际工作区改名和模块依赖分层校验后，85 项最终定向回归通过。已验证实际临时工作树切换、刷新失败后旧概览停用，以及回到原目录后可重新扫描并比较。

### 任务 4 · 离线示例和交付验证

- [x] 添加 `docs/mechanisms/project_overview.md`，包含初次和重复 `/project` 示例、两种改动的比较基准、会话生命周期及失败提示。同步 README 的交互命令和能力清单。
- [x] 添加 `examples/project_overview.py`，以 `TemporaryDirectory` 存放项目和用户数据，用模拟模型完成首次采集、改 README 后刷新以及普通请求收到新版概览。把示例加入现有离线示例索引。
- [x] 在项目根和项目虚拟环境中逐项运行以下命令。示例完成两次扫描及一次模拟模型请求。测试和编译退出码为零。按项目约定登记验收结果。

```powershell
.\.venv\Scripts\python.exe -m examples.project_overview
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
git diff --check
```

最终验收：511 项全量测试、31 个离线示例、独立示例运行、编译和差异检查通过。详细结果见[项目概览交付记录](../../progress/0015-project-overview.md)与[验收记录](../../verification.md#项目概览命令2026-12-05)。
