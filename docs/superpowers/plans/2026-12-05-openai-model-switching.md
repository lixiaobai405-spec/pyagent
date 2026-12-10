# OpenAI 接入与终端模型切换实施计划

> **执行说明**　按任务执行并更新检查项。可使用 `executing-plans` 或 `subagent-driven-development`。Git 提交与真实 API 验收按项目授权规则执行。

**目标**　在现有 Python Agent 中配置 MiMo 和 OpenAI，支持启动选模型、OpenAI 专属代理、在同一终端切换至新会话，以及按会话原模型续接。

**架构**　`AgentHome` 下的模型清单负责选择和隔离模型连接设置。模型切换与上下文重建复用完整问答、重建起点和会话交接，CLI 负责本地选择与预览。现有协议适配、工作区数据与用量记录继续承担各自职责。

**技术栈**　Python 3.11+、`tomllib`、`python-dotenv`、项目已锁定的 OpenAI SDK、pytest、PowerShell 7。

依据 [已确认设计 Q1–Q14](../specs/2026-12-05-openai-model-switching-design.md) · [会话上下文管理设计](../specs/2026-12-05-conversation-context-management-design.md) · [开发环境](../../environment/README.md)

---

## 开工检查与文件职责

- [x] 在目标工作区运行 `git status --short --branch`。当前代码已有会话保存和续接，尚无上下文重建入口。保留功能分支已有未提交改动。
- [x] 在仓库根用 `.\.venv\Scripts\python.exe -m pytest -q` 核对基线。2026-12-05 基线离线测试 561 项通过。

| 文件 | 职责 |
| --- | --- |
| `src/python_agent/model_profiles.py`、`src/python_agent/config.py` | 读取清单、解析指定凭据来源、隔离命名配置和通用设置。 |
| `src/python_agent/llm/openai.py`、`src/python_agent/llm/recovery.py` | 构造独立代理客户端，报告代理链路错误并保留其他恢复规则。 |
| `src/python_agent/mechanisms/conversations.py`、`src/python_agent/mechanisms/context/rebuild.py`、`src/python_agent/session.py` | 提交和恢复重建起点，保留问答来源、模型身份、补充说明和记忆设置。已存在的共用模块优先沿用。 |
| `src/python_agent/core/session.py`、`src/python_agent/core/events.py`、`src/python_agent/mechanisms/teams/`、`src/python_agent/mechanisms/scheduler/service.py` | 获取完成轮次，协调在途工作、事件和定时任务交接。 |
| `src/python_agent/cli.py`、`src/python_agent/session_cli.py`、`src/python_agent/model_cli.py` | 启动选模型，处理本地模型命令、预览和续接配置解析。 |

## 阶段一 · 启动选择模型与 OpenAI 专属代理

### 任务 1 · 清单读取和配置隔离

**文件**　新增 `src/python_agent/model_profiles.py`、`tests/test_model_profiles.py`。修改 `src/python_agent/config.py`。

- [x] 用下面的条目格式构造临时清单。`models.toml` 位于现有 `AgentHome` 路径下。`credential` 引用进程环境变量，或引用明确选定的文件及其中的变量。文件路径按用户数据目录解析相对路径，并支持绝对路径。模型配置支持现行的密钥字段，以及 MiMo 使用 Anthropic 协议时的显式 `auth_token` 凭据类型。示例值随机制文档交付。

```toml
[models.openai-luna]
provider = "openai"
protocol = "openai_responses"
model = "gpt-6-luna"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }

[models.mimo]
provider = "mimo"
protocol = "anthropic"
model = "mimo-v2.6-flash"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { file = 'D:\path\to\project\.env', env = "LLM_API_KEY" }
```

- [x] 在 `tests/test_model_profiles.py` 先覆盖两组临时工作区读取同一清单、清单热更新、缺失或损坏文件、无效简称、指定文件或进程环境两种凭据来源，以及校验和异常中凭据脱敏。用合成值验证 `.env` 的协议、端点和密钥及进程 `LLM_*` 均无法覆盖选中的 OpenAI 条目。以以下用例锁定 `model_profiles.resolve_model_settings` 入口，并检查 `API_TIMEOUT` 来自通用设置。

```python
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.model_profiles import resolve_model_settings


def test_named_openai_preserves_runtime_settings(tmp_path, monkeypatch):
    home = AgentHome(tmp_path / "data")
    home.root.mkdir()
    (home.root / "models.toml").write_text('''
[models.openai-luna]
provider = "openai"
protocol = "openai_responses"
model = "gpt-6-luna"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }
''', encoding="utf-8")
    dotenv = tmp_path / "launch.env"
    dotenv.write_text("MODEL_PROTOCOL=anthropic\nLLM_MODEL=mimo-v2.6-flash\n"
                      "API_TIMEOUT=17\nGOAL_EVALUATOR_MODEL_ID=mimo-evaluator\n", encoding="utf-8")
    monkeypatch.setenv("LLM_API_KEY", "offline-mimo-key")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai-key")
    settings = resolve_model_settings(home, "openai-luna", tmp_path, dotenv)
    assert (settings.protocol, settings.model) == ("openai_responses", "gpt-6-luna")
    assert settings.api_key == "offline-openai-key"
    assert settings.base_url == "https://api.openai.com/v1"
    assert settings.api_timeout == 17
    assert settings.evaluator_model is None
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/test_model_profiles.py tests/test_config.py`。先确认新增合同用例因新入口缺失而失败，实施完毕后重跑，预期全部通过。
- [x] 用 `tomllib` 读取清单，复用 `checked_path` 检查清单位置。输出可选模型时只读取公开字段。为选中条目解析凭据，校验服务、协议、模型、端点和代理配置。首批官方 OpenAI 条目绑定 `openai_responses` 和官方 HTTPS 端点。代理缺失、无效或与 MiMo 条目混配时给出可定位到条目的错误。缺失的清单仅在明确需要选择模型时提示。
- [x] 在 `Settings` 保留旧解析路径。选定模型时在模型协议校验前应用其连接字段，覆盖主凭据、基础 URL、模型、代理以及备用/评估模型。首版可选 `fallback_model`、`evaluator_model` 属于条目，缺省分别沿用禁用降级与跟随目标模型的现有语义。连接配置按数据字段构造，避免通过修改 `os.environ` 切换。代理值与凭据字段从 `repr` 排除。

### 任务 2 · 代理客户端与启动入口

**文件**　修改 `src/python_agent/cli.py`、`src/python_agent/llm/openai.py`、`src/python_agent/llm/recovery.py`。新增 `tests/integration/test_model_profiles_cli.py`，扩充 `tests/llm/test_providers.py` 和 `tests/core/test_recovery.py`。

- [x] 用测试替身捕获客户端构造参数。断言只有目标 OpenAI 客户端获得模型配置的代理，MiMo SDK、独立网页服务、进程环境和兼容性启动不被此次选择改写。模拟 SDK 包装的代理连接失败，断言错误脱敏、一次失败即返回、无直连请求。另验普通 `429` 与非代理恢复用例仍按现有规则。
- [x] 在 `cli.py` 加入 `--model <简称>`，只在交互启动或单次模型任务时解析清单。命名选项和启动脚本前置的 `--env-file` 共存。沿用 `Settings` 的通用参数与 CLI 覆盖，并在构造运行会话时重新校验已启用的 MiMo/Tavily 搜索配置。在新集成用例里故意提供两次 `--env-file`，验证最后一次选择的文件仍可提供通用设置。用损坏的模型清单测试普通启动和离线查询。
- [x] 在 OpenAI 客户端工厂有 `proxy_url` 时传入 SDK 支持的 `http_client`，使用锁定版本中的 `DefaultHttpx2Client` 和显式代理。关闭该客户端的环境代理继承并保留 TLS 校验。将 SDK 包装的代理失败、显式代理路径的连接阶段错误映射到可识别的脱敏错误，恢复层保留其终止本次调用的语义。对客户端构造与释放保留现有会话所有权边界。

```python
# 客户端工厂的目标构造方式
transport = DefaultHttpx2Client(proxy=settings.proxy_url, trust_env=False)
client = OpenAI(api_key=settings.api_key, base_url=settings.base_url,
                timeout=settings.api_timeout, max_retries=0, http_client=transport)
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/test_config.py tests/test_model_profiles.py tests/llm/test_providers.py tests/core/test_recovery.py tests/core/test_recovery_boundaries.py tests/integration/test_cli.py tests/integration/test_model_profiles_cli.py`。预期全部通过，且模拟的 `main([...,'--model','openai-luna'])` 只命中选中的 Responses 客户端。
- [x] 阶段检查点。用临时数据验证 `start.ps1`、`start.cmd` 的参数转发，核对原默认 MiMo 设置路径。此阶段交付判定依据为离线行为与模拟请求。

## 阶段二 · 终端切换与原模型续接

### 任务 3 · 共享重建起点与已完成问答

**文件**　新增 `src/python_agent/mechanisms/context/rebuild.py`、`tests/integration/test_model_switching.py`。修改 `src/python_agent/mechanisms/conversations.py`、`src/python_agent/core/session.py`、`src/python_agent/session.py`、`src/python_agent/session_cli.py`、`tests/mechanisms/test_conversations.py`。

- [x] 测试选取保存会话与临时会话的第 `1-3,6` 轮、选零条、再次带入已导入问答，以及预览与首条请求之间的内容边界。临时会话在 `CoreSession._run_turn` 以普通用户轮、存在 `final_text`、未中断为完整问答判定，进程内保存原文与最终答复。已保存会话取已提交历史及已有起点。非普通用户轮、旧工具记录和推理块通过断言留在原上下文。
- [x] 把选中的问答按时间顺序转换成普通用户与助手文本消息，保留可用的来源会话和轮次。用户单独选择会话说明和工作区记忆。新会话的记忆选项持久化后，按同一设置控制目录、召回、自动提取和合并，并测试 `--no-memory` 仍能关停这些路径。已导入内容放在历史的起点部分，新会话的普通问答从第 1 轮开始。
- [x] 给会话存储增加单独的重建起点与提交时间，兼容现有 v1 会话和已实现的共用格式。模型简称、模型身份和配置引用进入会话元数据，密钥和代理地址留在配置来源。保留实际问答时间戳的现行契约：`updated_at` 对应已提交轮次，`latest` 使用最近的完整轮次或已发布起点。重建起点可在零问答时恢复，之后从最新的普通提交恢复。
- [x] 基于已经存在的文件锁、原子 JSON 写入和 `meta.json` 发布边界，实现预备与发布。目标会话先持有写锁，写入起点并以预备快照初始化；目标准备成功后最后发布 `meta.json`。未发布的目标与半写起点在列表、`open` 和 `continue` 中不可见。测试注入起点写入失败、初始化失败和另一个进程争抢目标会话锁。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_conversations.py tests/integration/test_session_cli.py tests/integration/test_model_switching.py`。预期全通过，旧会话可续接，新会话在尚未形成首条回复时可列出、按 ID 打开并继续。

### 任务 4 · 会话交接与在途事件

**文件**　修改 `src/python_agent/core/session.py`、`src/python_agent/core/events.py`、`src/python_agent/mechanisms/teams/service.py`、`src/python_agent/mechanisms/teams/teammate.py`、`src/python_agent/mechanisms/scheduler/service.py`。场景测试放在 `tests/integration/test_model_switching.py`，机制竞态用例放在 `tests/mechanisms/test_scheduler.py` 和 `tests/mechanisms/test_teams.py`。

- [x] 增加测试令后台任务、活跃队友、待审批或待处理事件在预览后到达，验证确认切换时复查并保留原会话。注入准备失败后再向旧会话提交普通问题，验证旧写锁、旧模型与事件处理仍可用。
- [x] 在最终交接同步点暂缓旧会话接收和自动领取新工作，复查执行、队友与通知队列。失败时解除暂缓，成功路径先准备目标模型和存储，再释放旧会话的写锁与资源，启用目标事件循环。预览列出将结束的 Goal、空闲队友、活跃 MCP 连接和临时定时任务，已保存工作区扩展可显式重连。
- [x] 协调独立队友和定时线程。确认的持久任务交付状态由工作区存储承接，同一终端同一分钟切换保留持久 Cron 的去重标记。用受控时间验证 `tick` 只交付一次，避免旧队伍的迟到消息进入新模型。将这些检查、临时暂停与取消恢复做成上下文重建也可调用的交接逻辑。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_scheduler.py tests/mechanisms/test_teams.py tests/integration/test_model_switching.py`。预期全通过，取消或失败后仍只运行旧会话，成功后只运行新会话。

### 任务 5 · 接入 `/model` 与预览

**文件**　新增 `src/python_agent/model_cli.py`。修改 `src/python_agent/cli.py`，扩充 `tests/integration/test_model_switching.py`。

- [x] 用模拟模型验证 `/model` 显示当前模型与可选简称，`/model use openai-luna` 在同一终端依次完成选择、预览、确认及会话切换。模拟 `/model use` 给定无效编号、回车取消、无效代理与清单即时修改。用模型调用计数断言所有选择和预览命令均在本地完成。
- [x] 在终端输入边界处理 `/model`，按已确认格式展示目标、选中的完整问答、将带入的说明、记忆授权和会话结束提示。保留来源编号。只接受 `y` 确认，回车取消。将结果交给任务 4 的交接入口。目标成功后继续在原终端循环并显示新会话 ID、当前模型。模型清单修改后，下次输入命令重新读取。
- [x] 测试连续切换 MiMo → OpenAI → MiMo，覆盖旧会话可回查、只保留授权的问答、缺失独立搜索密钥时保留旧会话、首次 OpenAI 正常请求使用正确代理，以及请求后在用量记录中得到目标协议与模型。验证 `--no-memory`、`--trace`、工作区选择等通用选项对交接后仍生效。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_model_switching.py tests/integration/test_model_profiles_cli.py tests/integration/test_usage_terminal.py`。预期全部通过。

### 任务 6 · 自动解析续接配置

**文件**　修改 `src/python_agent/session_cli.py`、`src/python_agent/cli.py`，扩充 `tests/integration/test_session_cli.py` 和 `tests/integration/test_model_switching.py`。

- [x] 新增用例覆盖 `open`、`continue` 自动使用 OpenAI 配置，简称改名后唯一身份匹配，代理与同服务密钥更新，多项匹配时的显式选择，以及协议、端点或模型变更后的提示。旧 v1 会话沿用匹配的 `--env-file`，离线 `list`、`history`、追踪和用量在清单缺失、工作区移走或无凭据时仍可用。
- [x] `SessionTarget` 在获取写锁和构造客户端之前解析设置并复用 `model_identity()`。显式 `--model` 用于消歧时仍须匹配原身份。带配置引用的记录优先使用原简称及同一身份，再查找唯一匹配项。旧记录允许使用匹配的旧 `--env-file`。每次续接重新加载代理和凭据，离线模式继续在设置解析前返回。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_session_cli.py tests/integration/test_model_switching.py tests/integration/test_session_trace.py`。预期恢复前完成身份校验，跨模型不会收到来源会话的原始协议上下文。

## 最终验收与交付

### 任务 7 · 回归、示例、文档与真实验收

**文件**　新增 `docs/mechanisms/model_switching.md`、`examples/model_switching.py`。同步 `README.md`、`docs/environment/README.md`、`docs/mechanisms/conversation_sessions.md`、`docs/verification.md` 与 `docs/progress/README.md`。

- [x] 写离线示例，用临时清单和两种模拟模型从 MiMo 切到 OpenAI，选一轮问答，成功返回后退出，再从新会话 ID 续接。机制文档给出 `models.toml` 示例、凭据来源、OpenAI 代理、`--model` 与 `--env-file` 的组合、切换和错误修正方式。把实际项目配置和密钥留在本机。
- [x] 全量回归、源码编译、离线示例和补丁检查通过。最终 649 项离线测试通过，用时 78.18 秒。已登记[交付 0018](../../progress/0018-model-switching.md)。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
.\.venv\Scripts\python.exe -m examples.model_switching
git diff --check
```

- [ ] 真实验收在单独获得授权后进行。用临时工作区及合成文件，选中 `openai-luna`，让 `read_file` 读取固定标记并要求返回该标记。验收代理路径、成功的工具请求与结果配对、最终答复，以及 `/usage turn --details` 中的协议、模型和 token。按账本现有覆盖范围显示 OpenAI 费用未知，实际额度从对应组织的 OpenAI 控制台核查。将实际结果或尚待验收的边界记入交付记录。
