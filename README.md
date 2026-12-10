# Python Agent

一个可独立安装运行的 Python 编程 Agent 初版。整合 `learn-claude-code` 当前课程中的工具、权限、任务、技能、记忆、上下文压缩、后台任务、定时调度、团队协作、工作流和目标闭环。

当前为 **0.2.0 机制拆分学习版**：每个机制有独立实现、中文说明和默认离线的学习示例。建议先阅读 [学习路线](docs/learning-guide.md)、[架构与目录说明](docs/architecture.md) 和 [示例索引](examples/README.md)，再进入具体代码。

项目位于 `D:\codex-pj\python_agent\python_agent`，与原课程目录 `learn-claude-code` 平级。原课程目录不参与运行，移走原课程不影响本项目。上游机制、适配方式和限制见 [能力清单](docs/capabilities.md) 与 [来源说明](NOTICE.md)。

## 环境和安装

要求 Python 3.11+；Windows 使用 PowerShell 7（`pwsh`），Git worktree 能力另需 Git 和一个已有提交的仓库。此次已经创建了项目内 `.venv`，使用 Python 3.13.9。

在 PowerShell 中进入项目：

```powershell
Set-Location D:\codex-pj\python_agent\python_agent
.\.venv\Scripts\python.exe -m python_agent --help
```

重新安装时使用现有 Python 创建独立环境，避免直接在全局环境安装：

```powershell
uv venv .venv --python D:\anaconda\python.exe
uv sync --extra dev --locked
```

`uv.lock` 固定这次验收的依赖解析结果。其他机器将 `--python` 改成自己的 Python 路径。也可以在自行创建的虚拟环境内运行 `python -m pip install -e ".[dev]"`；此方式按 `pyproject.toml` 安装，不保证与锁文件版本完全一致。

## 先跑离线演示

不需要 API key，不会调用真实模型。使用课程的固定数据演示并发步骤、结果校验、journal（执行日志）和缓存续跑：

```powershell
.\.venv\Scripts\python.exe -m python_agent --demo
.\.venv\Scripts\python.exe -m python_agent --resume
```

首次结果应为 `OFFLINE DEMO: status=completed`；恢复后应出现 `agents=0 tokens=0`。产物位于当前工作目录的 `.runtime/demo/`，与真实工作流分开保存。

## 配置真实模型

支持 **Anthropic Messages**、**OpenAI Chat Completions** 与 **OpenAI Responses**。默认使用 **Anthropic Messages 兼容协议**，内部内容块也保持 Anthropic 风格，方便学习和继续开发。`.env.example` 以 **MiMo v2.6 Flash 国内按量付费**为例，不使用 Token Plan。历史 DeepSeek 真实联调与本次离线验收范围见 [验收记录](docs/verification.md)；MiMo 尚未做真实 API 验收。

```powershell
Copy-Item .env.example .env
```

自行编辑 `.env`，将 `LLM_API_KEY` 和 `LLM_MODEL` 的示例值替换为自己的配置；接入兼容服务时额外填写 `LLM_BASE_URL`。这是协议兼容入口，不保证每个第三方服务都支持相同的工具和内容块。

**协议选择**：`MODEL_PROTOCOL=anthropic|openai|openai_responses`，默认为 `anthropic`。下面以小米按量接口为例。

Anthropic 兼容端点：

```dotenv
MODEL_PROTOCOL=anthropic
LLM_BASE_URL=https://api.xiaomimimo.com/anthropic
LLM_MODEL=mimo-v2.6-flash
LLM_API_KEY=your-api-key
```

OpenAI 兼容端点：

```dotenv
MODEL_PROTOCOL=openai
LLM_BASE_URL=https://api.xiaomimimo.com/v1
LLM_MODEL=mimo-v2.6-flash
LLM_API_KEY=your-api-key
```

使用 Responses 时，将上一个示例的 `MODEL_PROTOCOL` 改为 `openai_responses`；地址仍为 `https://api.xiaomimimo.com/v1`。Responses 使用 `input`、`instructions` 和 `function_call_output`，详见 [Responses 学习说明](docs/mechanisms/responses.md)。切换协议时同时检查地址，项目不会自动改写已有真实 `.env`。

变量优先级为 `LLM_*` > 当前协议自己的旧名（`ANTHROPIC_*` 或 `OPENAI_*`）；另一协议的旧名永不参与解析，避免把凭据和端点交叉使用。旧名（含 `MODEL_ID`）继续可用；同名变量时进程环境变量覆盖 `.env`。

| 配置 | 含义 |
| --- | --- |
| `MODEL_PROTOCOL` | 协议选择：`anthropic`（默认）、`openai`（Chat Completions）、`openai_responses`（Responses） |
| `LLM_API_KEY` | API 密钥；当前协议的旧名 `ANTHROPIC_API_KEY`（Anthropic）或 `OPENAI_API_KEY`（OpenAI）仍可用，另一协议的名字不读取 |
| `LLM_AUTH_TOKEN` | 认证 token，与 `LLM_API_KEY` 至少配置一个；旧名 `ANTHROPIC_AUTH_TOKEN` 仅 Anthropic 协议可用 |
| `LLM_MODEL` | 主模型名称，由服务提供方确定；旧名 `MODEL_ID` |
| `LLM_BASE_URL` | 可选的兼容服务地址；当前协议的旧名 `ANTHROPIC_BASE_URL`（Anthropic）或 `OPENAI_BASE_URL`（OpenAI）仍可用；留空使用 SDK 默认端点 |
| `LLM_KEEP_REASONING` | 仅控制 Chat Completions 的 `reasoning_content` 回传，默认 true；Anthropic thinking 块、Responses reasoning 项目始终保留，不受该开关影响 |
| `FALLBACK_MODEL_ID` | 可选的过载降级模型 |
| `GOAL_EVALUATOR_MODEL_ID` | 可选的独立目标判断模型；默认同主模型 |
| `MAX_TURNS` | 每次会话唤醒的主模型调用上限，默认 40 |
| `GOAL_STOP_BLOCK_CAP` | Goal 连续阻止停止的次数阈值，默认 8 |
| `API_TIMEOUT` | 单次 API 请求超时秒数，默认 120 |
| `ENABLE_MEMORY` | 是否自动检索、提取和合并长期记忆，默认 true |

只读取 `--env-file` 指定的一个文件，默认是**启动命令所在目录**的 `.env`；不会向父目录搜索。已有进程环境变量优先，不会被 `.env` 覆盖。改变 `--workspace` 不会隐式改变配置文件位置。

真实任务会发生模型调用；记忆、上下文摘要、子 Agent、团队、工作流及目标判断也可能产生额外调用。可使用 `--no-memory` 关闭记忆相关调用。独立用量账本覆盖正式协议适配器的这些调用；原有主循环 token 数保留用于 Goal 预算。

每轮结束后自动显示用量和已知部分预估费用。交互模式可输入 `/usage`、`/usage turn`、`/usage session --details`、`/usage today`、`/usage all --details`。退出后可不配置密钥，直接查询当前工具工作目录的账本：

```powershell
.\start.cmd --usage today
.\start.cmd --usage all --details
```

账本位于用户数据目录中当前工作区的 `state/usage/requests.jsonl`。初版内置 MiMo 国内实时按量人民币价格，Flash 输入未命中 ¥1.00、命中 ¥0.02、输出 ¥2.00，单位均为百万 token。未知模型、缺失计量、其他服务不会冒充零费用；每次请求保存当时单价，不重算历史。详见 [用量账本中文说明](docs/mechanisms/usage.md)。本地金额是估算，实际扣费以服务商账单为准。

## 网页搜索与读取

默认关闭联网工具，启动加 `--web` 即可启用 `web_search` 与 `web_fetch`。主 Agent 继续使用 Anthropic；搜索工具内部独立调用 MiMo 官方 Chat Completions 联网插件，不转发整段主会话。需要在小米控制台开通联网插件，搜索会产生额外模型及插件费用。

```powershell
.\start.ps1 --workspace D:\codex-pj\python_agent\test-1 --web --no-memory --max-turns 6
```

进入 Agent 后输入：

```text
请调用一次 web_search 搜索“Python 官方 pathlib 文档”，最多返回3条来源，不要继续读取网页或再次搜索。
/usage turn --details
```

随后可让模型用 `web_fetch` 读取选定的公开网页。网页读取不执行JS，不访问本机/内网，不调用模型做摘要。搜索默认 Flash、关键词上限1；当前MiMo官方按量主端点可复用本地 `LLM_API_KEY`，主模型换服务商后通过 `MIMO_SEARCH_API_KEY` 独立配置。真实.env不会自动改写，也可使用 `ENABLE_WEB=true` 持续启用。

账本按模型token和服务端报告的插件调用数分开计量，终端展示费用拆分与合计；插件价格快照为国内16元/1000次，真实口径需与控制台核对。源码阅读、参数和离线验证见 [web中文机制说明](docs/mechanisms/web.md)，运行离线示例 `python -m examples.web` 不联网不收费。

也支持Tavily独立搜索。在现有本地.env配置以下内容，启动时继续加`--web`，主模型配置不变：

```dotenv
WEB_SEARCH_PROVIDER=tavily
TAVILY_API_KEY=在本地填写你的密钥
TAVILY_SEARCH_DEPTH=basic
# TAVILY_USD_PER_CREDIT=0.008
```

默认后端仍是`mimo`，改回`WEB_SEARCH_PROVIDER=mimo`即可切回。Tavily使用独立密钥，不使用LLM_API_KEY；失败不自动换后端。两个后端共用web_fetch。账本记录Tavily服务端返回的credits；美元/credit单价不填时美元费用未知，填入自己套餐的单价后才估算USD，并与CNY分开显示。额度消耗不代表实际现金扣款。离线学习运行`python -m examples.tavily`。

## 启动和使用

Windows 中直接双击项目根目录的 **`start.cmd`**，即可使用项目 `.venv` 进入交互模式。首次使用前先配置 `.env`；启动失败会保留窗口显示原因，不会自动安装依赖或覆盖配置。脚本从任意目录启动都会定位到项目目录。

也可在终端传入参数，或直接运行 PowerShell 脚本：

```powershell
.\start.cmd --demo
.\start.ps1 --workspace D:\your-project --no-memory
```

交互模式：

```powershell
.\.venv\Scripts\python.exe -m python_agent
```

指定任务工作目录，配置仍使用本项目 `.env`：

```powershell
.\.venv\Scripts\python.exe -m python_agent --workspace D:\your-project --env-file .\.env
```

单次任务，执行完退出；Shell 命令仍需在终端中逐条确认：

```powershell
.\.venv\Scripts\python.exe -m python_agent --no-memory --max-turns 20 "查看当前项目结构并给出说明"
```

也可使用 `.\.venv\Scripts\python-agent.exe`，参数相同。单次模式会接收本次任务的后台完成通知；需要多轮计划审批的团队任务建议在交互模式运行。单次模式遇到队友等待审批会返回 `needs_input`，退出时释放未完成任务的认领。

| 交互命令 | 作用 |
| --- | --- |
| `/project` | 采集或刷新当前工具目录的项目概览，显示项目入口、运行方式和 Git 改动 |
| `/goal 条件` | 设置完成条件并立即开始执行 |
| `/goal` | 查看目标、判断次数和主会话 token 数 |
| `/goal clear` | 清除当前目标 |
| `/trace`、`/trace list` | 查询当前轮、历史轮次和工具详情 |
| `/trace session`、`/trace turn <编号或轮次ID> [步骤]` | 从当前已保存会话回查执行轮次及工具步骤 |
| `/skills list`、`/skills reload` | 查看技能来源、启停及默认版本，或刷新并显示变更 |
| `/skills enable <来源:名称>`、`/skills disable <来源:名称>` | 在当前工作区启用或停用指定来源的技能 |
| `/mcp save <服务名>`、`/mcp remove-saved <服务名>`、`/mcp list` | 管理和查看当前工作区的服务清单 |
| `/mcp connect <服务名>`、`/mcp connect-saved`、`/mcp disconnect <服务名>` | 显式连接本次会话中的服务 |
| `/tasks` | 查看持久任务板 |
| `/team` | 查看当前队友 |
| `/compact` | 手动归档并摘要，产生模型调用。普通请求默认发送完整历史和工具结果 |
| `/help` | 查看命令 |
| `/quit` | 退出 |

例如：`/goal 修复当前项目的测试，直到测试命令退出码为 0，并给出验证证据`。主模型停止调用工具后，独立判断器检查当前对话；证据不足则继续。后台任务未完成时先等待，不提前判断。调用失败或达到上限不会被标记为成功，目标在当前会话中保留。

普通返回值：`allow` 表示当前轮结束；`achieved` 表示目标判断通过；`defer` 表示等待后台结果；`limit` 表示达到自动执行限制；`failed` 表示判断为无法完成；`error` 表示执行或判断异常。单次模式成功返回退出码 0，任务失败/未完成返回 1，配置错误返回 2，中断返回 130。

CLI 默认显示模型请求和工具执行进度，并按工作区在用户数据目录保存可查询的本地记录。退出会话后可执行 `pyagent --trace-history list`。查看详情、失败筛选和关闭追踪的方法见 [终端执行追踪](docs/mechanisms/terminal_trace.md)。

要在聊天原位展开命令输出，可用 `uv sync --locked --extra tui --inexact` 安装可选的 Textual，再执行 `pyagent --tui`。续接已保存聊天可用 `pyagent --tui --sessions open <会话ID>`。[终端界面用法](docs/mechanisms/terminal_trace.md#终端界面)

交互聊天支持 `/attach "文件路径"` 添加文本、PNG/JPG 和 PDF。Windows 截图可在 Textual 中按 `Ctrl+Alt+V`，或在普通终端输入 `/attach --clipboard`。可连续添加最多 3 张图片，再输入问题发送。[附件用法](docs/mechanisms/message_attachments.md)

前台交互终端会把模型最终回复渲染为带边框的 Markdown，包含对齐表格和高亮代码块。[终端回复排版](docs/mechanisms/terminal_reply.md)

Agent 可以用 `repo_map` 查看当前工作目录或指定子目录中的 Python 文件、类、函数与行号。地图在本地生成，支持限制输出长度。见 [代码库地图](docs/mechanisms/repo_map.md)。

进入交互模式后输入 `/project`，终端会就地生成概览。修改项目后再次输入 `/project`，可以看到最新概览和与上次采集相比观察到的变化。采集在本地完成，后续普通请求会使用当前目录的最新有效概览。重开或续接会话后可重新采集。见 [项目概览](docs/mechanisms/project_overview.md)。

## 会话管理

用 `pyagent --model <简称>` 选择 `model/` 厂商清单或用户数据目录 `models.toml` 中的模型。交互中用 `/model` 查看 OpenAI、MiMo 和 DeepSeek 的直连或代理状态并输入编号，也可用 `/model use <简称>` 直接选择。两种方式都会预览带入的问答，确认后在同一终端开启新会话。[密钥和代理配置](model/README.md) · [模型切换](docs/mechanisms/model_switching.md)

用 `pyagent --sessions list` 查看所有已登记工作区和会话。`--sessions list --workspace .` 只查看当前目录。用 `--sessions new "需求讨论"` 新建可保存的会话，退出后用 `--sessions continue` 进入当前工作区最近完成保存的会话。也可以通过会话 ID 执行 `open`、`history` 和 `rename-session`，或通过工作区 ID 执行 `rename-workspace`。 [会话命令与运行边界](docs/mechanisms/conversation_sessions.md)

每个完成轮次同时保存可续接的上下文与可逐条回看的原文。普通 `pyagent` 启动适合临时交互。`--resume` 用于离线工作流演示。

`pyagent --sessions history <会话ID>` 给已保存的聊天轮次编号。用 `pyagent --sessions trace <会话ID> [编号或轮次ID] [步骤]` 离线回查该会话的执行记录，包含有明确归属的未提交轮次。 [会话追踪回查](docs/mechanisms/terminal_trace.md)

## 工作区数据

CLI 通过 [用户数据目录](docs/mechanisms/centralized_storage.md) 按工作区集中存放下列数据。本机目录是 `D:\.pyagent`。每个工作区的数据位于其中 `workspaces/<工作区ID>/`，工具操作的项目目录通过 `--workspace` 选择。

| 集中目录内的相对路径 | 内容 |
| --- | --- |
| `sessions/` | 可续接的普通会话及聊天原文 |
| `extensions.json` | 工作区保存的 MCP 服务选择 |
| `skill-preferences.json` | 工作区保存的技能停用偏好 |
| `state/tasks/` | 任务、依赖和认领状态 |
| `state/memory/` | 长期记忆及索引 |
| `state/traces/` | 按轮次保存的工具执行记录和经脱敏的命令输出 |
| `state/usage/` | 模型和外部服务用量 |
| `artifacts/transcripts/` | 压缩前的对话归档 |
| `artifacts/tool-results/` | 较大的工具结果 |

项目目录中的 `.mailboxes/`、`.worktrees/`、`.runtime/` 和 `.scheduled_tasks.json` 分别保存团队消息、Git 工作树、工作流快照和持久定时任务。离线演示产物在项目目录的 `.runtime/demo/`。

内置技能有 `agent-builder`、`code-review`、`mcp-builder` 和 `verify-change`。项目技能放在工作区 `.pyagent/skills/<名称>/SKILL.md`，兼容已有的根 `skills/`。全局技能放在用户数据目录的 `skills/`，可用多级目录分类。同名技能默认按项目、全局、内置的顺序选择，也可用 `builtin:code-review` 这样的限定名。主 Agent、临时子 Agent 和团队队友可按需读取启用的 Skill 正文及其文本引用。PDF 技能可按需添加。[工作区 Skill 管理](docs/mechanisms/skills.md)

## 测试和边界

本地改动按受影响范围运行必要的定向测试。命令示例见 [本地开发与验证](docs/environment/README.md#本地开发与验证)。

此次验收使用模拟模型和临时工作区，包括真实 PowerShell 执行与跨进程文件锁。验证范围与结果见 [验收记录](docs/verification.md)。

- 可选扩展 `mcp` 提供本地 `docs_local`，以及远程 Microsoft Learn、高德地图和 Context7。高德需配置 `AMAP_MAPS_API_KEY`，Context7 支持匿名访问。扩展 `mcp-weather` 另安装 IBM 的 Open-Meteo 天气服务。连接方法见 [MCP 工具接入](docs/mechanisms/mcp.md)。
- 文件工具可读取明确指定的工作区外路径，普通模式限制外部写入。输入 `/permissions full-access` 可为同一 Agent Home 的所有会话开启完全访问，无需逐条审批 Shell 或已接入的 MCP 工具。输入 `/permissions ask` 可全局关闭完全访问。[工具审批](docs/mechanisms/permissions.md)
- 团队分工确认主要继承课程的系统提示约束；未实现独立、持久的用户授权账本。无需并行的任务优先使用主 Agent。
- 定时器仅在交互进程运行时触发，按本机本地时间计算；未运行期间不会提供系统级常驻调度。
- 工作流可用 `Workflow(name, args, resume_from_run_id)` 续跑。通过会话管理保存的普通会话支持续接，当前 Goal 和队友进程随终端生命周期管理。
- 运行源码按 `core/`、`llm/`、`tools/`、`mechanisms/`、`infrastructure/` 组织；旧集中运行时已迁出。组件通过普通导入和显式依赖组装，未引入额外 Agent 编排框架。
