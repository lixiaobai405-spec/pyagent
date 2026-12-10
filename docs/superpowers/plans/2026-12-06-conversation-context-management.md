# `/context` 会话上下文管理实施计划

> **执行方式**　使用 `subagent-driven-development` 分阶段实现。每一阶段先验证行为，再复核设计和实现，完成后更新清单。

**目标**　交付本地会话补充说明、会话级记忆排除，以及按已保存问答重建和续接新会话。

**架构**　在现有会话存储上增加可单独更新的上下文设置，沿用模型切换已经建立的重建起点、写锁、暂存和交接流程。`/context` 在终端本地路由，后续请求复用现有提示词和记忆过滤接口。

**技术栈**　Python、`AgentHome`、现有 JSON 会话存储和文件锁、项目 `.venv` 及模拟模型。[正式设计（Q1–Q12）](../specs/2026-12-05-conversation-context-management-design.md)

## 执行约定

从仓库根目录按阶段顺序执行。测试使用 `tmp_path`、`TemporaryDirectory` 或显式指定的系统临时目录，测试环境设置独立的 `PYAGENT_HOME`。正式环境继续沿用 `D:\.pyagent`。保留当前分支中的会话、模型切换和记忆管理改动。Git 操作沿用项目授权规则。[开发环境](../../environment/README.md)

## 阶段 1 · 会话设置和兼容存储

- [x] 扩展 `mechanisms/context/rebuild.py`、`mechanisms/conversations.py`。定义一份含 `note` 和 `excluded_memory_ids` 的上下文设置，通过现有会话写入租约原子持久化。独立设置文件缺失时读取重建起点带入的说明和排除项，允许明确清空旧值。旧会话和旧版本的重建文件照常读取。新增重建起点可保存初始排除项，随现有暂存及发布边界生效。
- [x] 在 `tests/mechanisms/test_conversations.py` 与 `tests/mechanisms/test_rebuild.py` 覆盖旧数据读取、说明和排除的保存及清空、重建新设置原子发布、失效写入租约及失败时保留前一份数据。检查设置更新只针对会话设置文件，保留正常聊天轮次和续接消息快照。
- [x] 定向验证以下测试，验证旧会话与 `/model use` 不回归。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_conversations.py tests/mechanisms/test_rebuild.py tests/integration/test_managed_session.py tests/integration/test_model_switching.py
```

**阶段验收**　独立回归 42 项通过。补齐旧数据、过期租约、原子替换失败和退出期间暂不释放写锁的用例后，定向回归 54 项通过。实施前的相关基线另有 48 项通过。

## 阶段 2 · 补充说明、记忆排除和模型请求

- [x] 在 `session.py` 将会话设置加载到运行时，并用同一入口保存或替换。每次构造下一次提示时，说明独立于聊天文本传入，记忆排除传给已有目录、召回候选和正文过滤。临时会话支持说明。记忆排除需要已保存会话，工作区自动提取与整理继续使用工作区状态。
- [x] 新增 `context_cli.py` 和终端本地分派，接入 `set/show/clear` 和 `memory list/exclude/restore`。`list` 显示启用、停用、当前会话排除及失效项，需要时标记直接合并去向。禁用工作区记忆的运行状态显示在列表。按稳定 ID 验证新增排除，允许恢复失效排除。更新 `/help`，防止合规入口将命令当成模型任务。
- [x] 在 `tests/integration/test_context_cli.py` 捕获实际模拟模型请求。验证本地命令无模型调用和聊天写入、当前指令优先提示、临时重开、已保存续接、独立工作区状态、自动提取与合并入口及删除合并后的排除状态。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_context_cli.py tests/integration/test_memory_prompt.py tests/integration/test_cli.py tests/integration/test_session.py
```

**阶段验收**　52 项定向与架构测试通过，包含 6 项新增 CLI 集成用例。

## 阶段 3 · 选择、预览、交接和续接

- [x] 扩展 `context_cli.py`，复用 `model_cli.py` 中的问答范围解析和现有交接。`--keep` 使用新问答编号，`--keep-imported` 使用带入编号。验证范围后按旧来源和历史顺序带入，支持 `--keep none`、`--without-note` 和可重复的 `--exclude-memory`。默认继承说明和已保存排除，明确选择空起点时生成空问答列表。预览列出原文、最初来源、说明、召回范围和结束影响，直接回车取消。
- [x] 确认时复核原会话仍可交接。使用当前模型身份和工作区暂存新会话，初始化成功后发布并切换。失败保留原会话，原有历史和追踪可查询。核对只带入选中问答、独立的重建起点编号、新问答从第 1 轮开始、首条新回复前可 `open` 或 `continue`。检查同一工作区级队友、任务和定时调度边界，保持原模型切换行为。
- [x] 在 `tests/integration/test_context_cli.py` 覆盖无效参数、取消、空起点、选取和再次重建、失效排除继承、写锁或初始化失败、预览后工作状态改变、快照持久化及续接模型请求。运行会话、追踪及模型切换回归。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_context_cli.py tests/integration/test_session_cli.py tests/integration/test_session_trace.py tests/integration/test_model_switching.py tests/core/test_session_handoff.py
```

**阶段验收**　57 项定向测试通过。补齐调度和事件线程启动失败回滚、暂存期间暂停事件，以及旧会话关闭后新会话开始处理的用例。独立扩展回归 87 项通过。

## 阶段 4 · 用法、离线示例和交付验证

- [x] 更新 `docs/mechanisms/context.md` 和普通会话说明，补充 `examples/conversation_context.py` 与示例索引。用临时工作区和模拟模型演示说明、重建和排除。核对命令帮助和正式数据路径解析。
- [x] 运行全量离线测试、编译、示例及差异检查。登记各阶段的实际验证结果，更新进度索引、交付记录和正式设计状态。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
.\.venv\Scripts\python.exe -m examples.conversation_context
git diff --check
```

**阶段验收**　全量离线测试 785 项通过，耗时 103.28 秒。源码编译、CLI 帮助、离线示例和差异检查均通过，测试及示例数据使用系统临时目录。[交付记录](../../progress/0020-conversation-context-management.md)
