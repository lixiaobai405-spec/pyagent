# 工作区记忆管理实施计划

> **执行方式**　建议按阶段派子 Agent 实现，逐阶段验证后再继续。实际实施时选用 `subagent-driven-development` 或 `executing-plans`，按下方清单记录结果。

**目标**　交付工作区记忆的本地管理命令，以及人工和自动写入共用的稳定 ID、版本与冲突规则。

**架构**　`MemoryStore` 负责记录、索引和一次提交中的一致性。本地命令、自动提取和自动合并共用其写入接口。模型提示使用同一份召回视图，工作区记忆模块为未来 `/context` 会话命令提供 ID 查询、合并来源及排除过滤接口。

**技术栈**　Python、现有 Markdown 记录、项目虚拟环境 `.venv`、`pytest`、`AgentHome`、跨平台文件锁与模拟模型。依据[正式设计](../specs/2026-12-05-workspace-memory-management-design.md)和[技术栈与运行环境](../../environment/README.md)。

---

## 范围与执行顺序

- 阶段 1 → 阶段 2 → 阶段 3 → 阶段 4 → 阶段 5 → 阶段 6。每阶段先加该阶段的回归用例，再实现并运行定向验证。阶段 4 和 5 共用 `consolidation.py` 与记忆用量入口，按顺序移交。
- 在仓库根目录用 PowerShell 运行下列命令。自动化用 `tmp_path` 或 `TemporaryDirectory` 建立工作区和用户数据目录。CLI 测试显式传 `--agent-home`，模拟模型和抛错哨兵用于核对是否发生模型初始化或请求。实际仓库的 `D:\.pyagent` 不用于实施验证。
- 本计划交付工作区记忆及排除过滤接口。`/context rebuild`、会话级排除的落盘和交互属于[独立的会话上下文设计](../specs/2026-12-05-conversation-context-management-design.md#会话级记忆排除)。工作区记忆先用带有排除 ID 的测试验证接口。

| 已确认的要求 | 主要验收阶段 |
| --- | --- |
| Q1–Q3、Q7–Q11 的查看、编辑、启停、删除和手工新增 | 阶段 2，停用对模型请求的影响由阶段 3 验收。 |
| Q4 的稳定 ID、旧文件和统一存储 | 阶段 1。 |
| Q5–Q6 的合并身份和旧排除、Q12 的统一维护 | 阶段 3、4、5。 |
| Q13–Q14 的并发版本、去重、明确更正及冲突处理 | 阶段 1、4、5。 |

## 文件与职责

| 文件 | 职责 |
| --- | --- |
| `src/python_agent/mechanisms/memory/models.py` | 记录字段、稳定 ID、Markdown 解析、完整内容查重与模型操作输入校验。 |
| `src/python_agent/mechanisms/memory/store.py` | 工作区快照、基于版本的读写、显式补 ID、合并提交、索引和失败恢复。 |
| `src/python_agent/memory_cli.py`（新增）、`src/python_agent/cli.py` | 离线查询和升级、交互 `/memory`、草稿预览与确认。 |
| `src/python_agent/mechanisms/memory/retrieval.py`、`src/python_agent/core/prompts.py` | 从同一过滤后的记录视图构建目录、辅助召回候选与正文。 |
| `src/python_agent/mechanisms/memory/consolidation.py`、`src/python_agent/bootstrap.py` | 在现有自动写入入口应用提取、更正、冲突提示与来源明确的整理操作。 |
| `tests/mechanisms/test_memory.py`、`tests/mechanisms/test_memory_management.py`（新增） | 现有回归、存储竞争、版本、提取与合并。 |
| `tests/integration/test_memory_cli.py`、`tests/integration/test_memory_prompt.py`（均为新增） | 离线与交互入口，模拟模型请求检查和工作区隔离。 |
| `docs/mechanisms/memory.md`、`examples/memory.py`、`docs/progress/README.md` | 机制、实际可运行的离线示例及交付登记。 |

## 阶段 1 · 稳定 ID、存储和显式升级

- [x] 在 `tests/mechanisms/test_memory_management.py` 写失败用例。覆盖同名不同正文、相同字段去重、旧 Markdown 读取无写入、按原路径补 ID、重复升级、启停或编辑保留 ID、来源字段及两个工作区隔离。增加跨进程同时新增和版本过期用例。以此用例定义最小存储接口。

```python
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft


def test_same_title_can_have_distinct_stable_ids(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    front = MemoryDraft("测试命令", "project", "前端测试", "执行 npm test")
    back = MemoryDraft("测试命令", "project", "后端测试", "执行 pytest")
    first, created = store.create(front, via="manual")
    second, _ = store.create(back, via="auto")
    duplicate, created_again = store.create(front, via="auto")
    assert created and not created_again
    assert first.id != second.id and duplicate.id == first.id
```

- [x] 加入 `MemoryDraft(name, type, description, body)` 和包含 `id`、`filename`、`status`、来源、`merged_from`、`revision` 的 `MemoryRecord`。用当前记录原始字节计算版本指纹。用完整编辑字段和正文做等值比较，保留大小写等可能改变命令含义的内容。为新记录分配 `mem_` 前缀 ID。保留旧存储入口的现有调用形式，逐步迁移调用方。
- [x] 新增 `snapshot()`、`create(draft, via=...)`、`update(id, draft, expected_revision=..., via=...)`、`set_status(id, status, expected_revision=...)`、`delete(id, expected_revision=...)`、`upgrade_legacy(expected_revisions)`。写入方法在同一工作区锁内重查旧版本、状态和重复记录。对已有无 ID 的记录，保留文件路径和正文，读取快照时标识待升级。升级复核确认时看到的文件版本，再新增元数据。覆盖空工作区及缺少 `.lock` 的旧目录，查询使用既有锁的只读打开方式，发现并发建立锁时重读快照。迁移阶段为旧的文件名写入及全目录替换入口加 ID 保护，以免过渡期的旧自动写入覆盖受管理的记录。阶段 4 和 5 接入版本化接口后，常规写入不再依赖旧入口。旧兼容入口继续保护停用及受 ID 管理的记录。
- [x] 把受影响的 Markdown 与 `MEMORY.md` 作为一次提交发布。应用现有临时文件与 `os.replace` 模式。多文件提交先在同目录保存可恢复的旧版本及提交状态，再发布变更。失败时恢复原版本。模拟中断时，读者按最后已提交版本读取，下一次持锁写入先完成恢复，再清理已完成的提交记录。永久删除成功后清理本次提交用的临时数据。覆盖故障发生在替换正文后、索引发布前以及提交标记后这三个位置。
- [x] 运行下列定向验证。第一次运行要求新能力用例出现预期失败。实现后要求新增用例和原有路径、索引、锁及工作区隔离回归通过。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_memory_management.py tests/mechanisms/test_memory.py tests/mechanisms/test_agent_home.py
```

**阶段验收**　43 项定向离线测试通过，覆盖稳定 ID、跨进程去重、旧记录升级、三处提交中断和失败回滚。

## 阶段 2 · 离线查询、升级与交互管理

- [x] 在 `tests/integration/test_memory_cli.py` 覆盖 `list`/`show` 的空目录、启停过滤、完整正文、不同工作区和离线启动。将 `run_live`、模型配置读取与客户端构造设置为失败哨兵。对 `upgrade`、`add`、`edit`、`delete` 分别验证确认、直接回车取消和预览后记录变化。用模拟编辑器写多行 Markdown 草稿，测试格式无效和保存竞争。

```python
import pytest

from python_agent import cli


def test_offline_memory_list_does_not_start_model(tmp_path, monkeypatch, capsys):
    def unexpected_live_start(*args, **kwargs):
        pytest.fail("offline memory query called run_live")

    monkeypatch.setattr(cli, "run_live", unexpected_live_start)
    home = tmp_path / "agent-home"
    assert cli.main(["--agent-home", str(home), "--workspace", str(tmp_path),
                     "--memory", "list"]) == 0
    assert "记忆" in capsys.readouterr().out
    assert not home.exists()
```

- [x] 在 `memory_cli.py` 集中解析并执行 `list`、`show`、`upgrade` 及 `/memory` 的子命令。`cli.py` 在 `run_live` 之前分派双横线入口，仅在 `--memory list` 接受 `--status`，继续沿用现有 `--workspace` 解析。交互终端在普通聊天提交前分派 `/memory`。交互使用当前会话的 `MemoryStore` 和终端输入输出，草稿等待期间释放工作区写锁，使用当前运行实例的终端读取确认。写操作显示结果。只读查询、取消和无效输入避免写入工作区注册文件、聊天历史及索引。
- [x] 临时草稿只编辑 `name`、`type`、`description` 和正文。`edit` 的草稿同时保存它所读取的版本。Windows 支持配置编辑器和记事本，使用独立的进程参数传草稿路径，以终端确认读取保存后的文件为准。检测到版本竞争时保留草稿，显示当前已保存版本，要求使用更新后的预览重新确认。删除可直接作用于启用或停用记录，复用同一版本检查。
- [x] 运行下列命令。预期离线查询跳过模型初始化，交互命令不产生普通模型轮次，取消和版本冲突保持已保存内容。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_memory_cli.py tests/integration/test_cli.py tests/integration/test_centralized_state.py
```

**阶段验收**　67 项定向离线测试通过，覆盖本地分派、只读、草稿、版本冲突、Windows 换行、会话及模型切换回归。

## 阶段 3 · 主提示与召回共用过滤视图

- [x] 在 `tests/integration/test_memory_prompt.py` 通过模拟选择模型和主模型获取实际输入。使用启用、停用、会话排除、已升级和未分配 ID 的记录，覆盖选择器超时后的本地回退。检查不同工作区与恢复后的状态。测试通过直接传入排除 ID 验收接口。

```python
prompt = builder.build(state, excluded_memory_ids={excluded.id})
assert enabled.description in prompt
assert disabled.description not in prompt and disabled.body not in prompt
assert excluded.description not in prompt and excluded.body not in prompt
assert excluded.description not in str(selector.calls)
```

- [x] 在 `PromptBuilder.build(state, *, excluded_memory_ids=())` 中取得按状态及会话排除过滤的快照。`MemoryRetriever.load(messages, *, snapshot=None)` 使用传入的视图生成召回候选和正文，回退也选择同一候选。组装主提示前复核目录项及正文的 ID、状态和版本，移除本次选择期间变为不可用的条目。下一次请求重新取工作区快照。保持 `ENABLE_MEMORY` 和 `--no-memory` 的既有开关行为。
- [x] 提供 `MemoryStore.get(id)` 和 `MemoryStore.find_merge_result(old_id)` 查询当前记录或现存直接合并结果，返回 `MemoryRecord` 或 `None`。会话的排除 ID 仅传入召回视图。若 ID 已消失，查询能区分仍可查到直接合并去向和原记录已不存在。
- [x] 运行下列命令。预期停用及排除内容均不进入主提示或选择器，恢复只改变未被会话排除的记录。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_memory_prompt.py tests/mechanisms/test_memory.py tests/core/test_recovery_boundaries.py
```

**阶段验收**　计划定向回归 34 项通过，扩展回归 88 项通过。主提示、选择候选、关键词回退和正文共用过滤视图，覆盖选择期间跨终端修改、停用及删除。

## 阶段 4 · 自动提取、明确更正和冲突提示

- [x] 更新 `tests/mechanisms/test_memory.py` 的模拟提取响应。覆盖新建、精确重复、同名不同事实、临时信息、引用无效、停用本地查重、明确更正保留 ID、证据不足提示，以及用户修改与自动计算同时发生的场景。用同一个明确更正用例分别验证 `created_via` 为 `manual` 和 `auto` 的记录。

```python
update_response = {
    "op": "update", "target_id": saved.id, "scope": "persistent",
    "evidence": "本地开发端口已改为 8000",
    "name": "本地开发端口", "type": "project",
    "description": "本地开发服务使用 8000 端口", "body": "启动后访问 8000 端口。",
}
# 模拟模型返回上述操作。用户原文包含 evidence 时，主存储的原 ID 正文更新为 8000。
# 换成 op=conflict 或 evidence 缺失时，源记录留在原版本，终端提示可核对的变化。
```

- [x] 在现有 `MemoryConsolidator.extract()` 请求中使用预算内的启用目录和正文片段。模型返回 `create`、`update` 或 `conflict` 操作。交互运行时的 `create` 和 `update` 均核对本轮用户原文证据，排除引用块和代码块。`update` 带目标 ID 及完整新字段，目标属于请求中提供的启用记录，且提交时版本匹配。显式 `conflict` 或目标可定位但证据不足时，在终端显示 ID 和待核对变化，候选退出本轮保存。最终回归覆盖已删除记录仅凭旧聊天无法重新创建，以及用户明确重述后可创建新 ID。
- [x] `create` 通过 `MemoryStore.create()` 在持锁时检查全部状态的等值记录。`update` 通过 `MemoryStore.update()` 维护同一 ID。目录、摘要或标题相同的部分匹配可作为语义线索，完整字段和正文一致才直接去重。保留 `scope` 及临时信息过滤，以及现有自动写入触发方式和调用用途计量。稳定 ID 尚未补齐的目标先提示升级，由当前生效记录继续参与召回。
- [x] 运行下列命令。预期正常提取继续写入，已确认的更正在同一 ID 生效，模糊候选和过期结果保持原存储。测试检查合成用户原文、模型响应和终端提示。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_memory.py tests/mechanisms/test_memory_management.py tests/integration/test_memory_prompt.py tests/integration/test_memory_cli.py
```

**阶段验收**　独立验证 139 项、最终扩展回归 146 项通过，覆盖统一来源规则、当前用户请求的更正证据、通知与旧历史、版本变化、冲突保护及运行时与用量回归。

## 阶段 5 · 自动合并、新 ID 与合并来源

- [x] 在 `tests/mechanisms/test_memory.py` 改用引用来源的模拟合并响应，保留既有阈值、存储回滚与跨实例读取回归。增加单条精炼、两条合成一条、手工与自动来源共同合并、停用来源拒绝、重复消费拒绝、未知 ID 拒绝、未被引用的记录保持原状，以及合并中途来源变化。

```python
groups = [{"op": "merge", "source_ids": [first.id, second.id]}]
# 模拟规划返回 groups，再以两条指定来源生成合并结果。
merged = store.find_merge_result(first.id)
assert merged.id not in {first.id, second.id}
assert set(merged.merged_from) == {first.id, second.id}
assert store.find_merge_result(second.id).id == merged.id
# 用 excluded_memory_ids={first.id} 验证新 ID 可以召回。
```

- [x] 保留现有整理触发条件。规划模型返回 `refine` 或 `merge` 和源 ID。拒绝未知来源、重复消费、停用记录及缺 ID 的来源。按已验证的来源生成正文，单条精炼输入只含该条旧记录，多条合并输入只含该组来源。没有显式操作的记录继续保留。
- [x] 接入 `MemoryStore` 的同组版本检查和一次提交。`refine` 调用同 ID 更新，`merge` 原子发布新记录并移除已确认的源记录。新 ID 由宿主分配，`merged_from` 仅写直接来源。用失效来源版本、损坏模型响应和索引写入失败注入，验证当前记录一致且旧排除可回查。核对 `bootstrap.py` 中的自动写入及用途计量仍沿用既有入口。
- [x] 运行下列命令。预期来源不重叠，分配新 ID 后原排除未转移，所有已保存记录与索引在竞争和失败中保持一致。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_memory.py tests/mechanisms/test_memory_management.py tests/integration/test_memory_prompt.py tests/integration/test_centralized_state.py
```

**阶段验收**　独立验证 100 项通过，补充停止信号覆盖后 102 项通过。验证单条精炼、合并新 ID、旧排除、来源竞争及回滚。

## 阶段 6 · 机制说明、离线示例和最终验证

- [x] 更新 `docs/mechanisms/memory.md`。说明常用命令、`D:\.pyagent` 的工作区路径、旧记录显式补 ID、停用和删除的实际影响、明确更正与冲突提示、合并产生的新 ID，以及未来 `/context` 的接口边界。
- [x] 更新 `examples/memory.py`。使用 `TemporaryDirectory` 和模拟输出展示人工新增、自动更正沿用 ID、停用与恢复、合并新 ID 和排除过滤的输入输出。保留现有示例入口。
- [x] 运行全量离线测试、编译、CLI 帮助和示例。测试数据与示例均位于系统临时目录，帮助包含 `--memory`。已核对本功能的变更范围。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
.\.venv\Scripts\python.exe -m python_agent --help
.\.venv\Scripts\python.exe -m examples.memory
git diff --check
```

- [x] 更新 `docs/progress/README.md` 和[工作区记忆管理交付记录](../../progress/0019-workspace-memory-management.md)，记录验证结果与当前边界。

**最终验收**　749 项全量离线测试通过，耗时 109.80 秒。独立离线 CLI 冒烟、`examples.memory`、源码编译、帮助和差异检查均通过。最终复核补充了粘贴日志与引用片段的证据过滤，以及旧聊天无法单独重建已删除记录的回归。
