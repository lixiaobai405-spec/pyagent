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

支持 **Anthropic Messages** 与 **OpenAI Chat Completions** 两种协议，默认使用 **Anthropic Messages 兼容协议**。默认入口仍是 Anthropic Messages 兼容入口：`MODEL_PROTOCOL=anthropic` 时用 `ANTHROPIC_BASE_URL`（或中立的 `LLM_BASE_URL`）指向兼容端点。验收期间用 DeepSeek 的 **OpenAI 兼容端点**做过一次真实调用（见 [验收记录](docs/verification.md)），该次任务产生真实 token 费用；Anthropic 路径本身尚未对真实端点运行。

```powershell
Copy-Item .env.example .env
```

自行编辑 `.env`，将 `LLM_API_KEY` 和 `LLM_MODEL` 的示例值替换为自己的配置；接入兼容服务时额外填写 `LLM_BASE_URL`。这是协议兼容入口，不保证每个第三方服务都支持相同的工具和内容块。

**协议选择**：`MODEL_PROTOCOL=anthropic|openai`，默认为 `anthropic`。以下两种协议都以 DeepSeek 的兼容端点为例。

Anthropic 兼容端点：

```dotenv
MODEL_PROTOCOL=anthropic
LLM_BASE_URL=https://api.deepseek.com/anthropic
LLM_MODEL=deepseek-flash
LLM_API_KEY=your-api-key
```

OpenAI 兼容端点：

```dotenv
MODEL_PROTOCOL=openai
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
LLM_API_KEY=your-api-key
```

变量优先级为 `LLM_*` > 当前协议自己的旧名（`ANTHROPIC_*` 或 `OPENAI_*`）；另一协议的旧名永不参与解析，避免把凭据和端点交叉使用。旧名（含 `MODEL_ID`）继续可用；同名变量时进程环境变量覆盖 `.env`。

| 配置 | 含义 |
| --- | --- |
| `MODEL_PROTOCOL` | 协议选择：`anthropic`（默认）或 `openai` |
| `LLM_API_KEY` | API 密钥；当前协议的旧名 `ANTHROPIC_API_KEY`（Anthropic）或 `OPENAI_API_KEY`（OpenAI）仍可用，另一协议的名字不读取 |
| `LLM_AUTH_TOKEN` | 认证 token，与 `LLM_API_KEY` 至少配置一个；旧名 `ANTHROPIC_AUTH_TOKEN` 仅 Anthropic 协议可用 |
| `LLM_MODEL` | 主模型名称，由服务提供方确定；旧名 `MODEL_ID` |
| `LLM_BASE_URL` | 可选的兼容服务地址；当前协议的旧名 `ANTHROPIC_BASE_URL`（Anthropic）或 `OPENAI_BASE_URL`（OpenAI）仍可用；留空使用 SDK 默认端点 |
| `LLM_KEEP_REASONING` | 仅对 OpenAI 协议生效：是否保留并回传 `reasoning_content`，默认 true；DeepSeek 带工具调用时必须开启。Anthropic 适配器始终保留并回放 thinking 块，不受该开关影响 |
| `FALLBACK_MODEL_ID` | 可选的过载降级模型 |
| `GOAL_EVALUATOR_MODEL_ID` | 可选的独立目标判断模型；默认同主模型 |
| `MAX_TURNS` | 每次会话唤醒的主模型调用上限，默认 40 |
| `GOAL_STOP_BLOCK_CAP` | Goal 连续阻止停止的次数阈值，默认 8 |
| `API_TIMEOUT` | 单次 API 请求超时秒数，默认 120 |
| `ENABLE_MEMORY` | 是否自动检索、提取和合并长期记忆，默认 true |

只读取 `--env-file` 指定的一个文件，默认是**启动命令所在目录**的 `.env`；不会向父目录搜索。已有进程环境变量优先，不会被 `.env` 覆盖。改变 `--workspace` 不会隐式改变配置文件位置。

真实任务会发生模型调用；记忆、上下文摘要、子 Agent、团队、工作流及目标判断也可能产生额外调用。可使用 `--no-memory` 关闭记忆相关调用。主会话 token 统计不包含这些辅助调用，不应视为完整费用账单。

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
| `/goal 条件` | 设置完成条件并立即开始执行 |
| `/goal` | 查看目标、判断次数和主会话 token 数 |
| `/goal clear` | 清除当前目标 |
| `/tasks` | 查看持久任务板 |
| `/team` | 查看当前队友 |
| `/compact` | 使用模型压缩当前对话；可能产生 API 调用 |
| `/help` | 查看命令 |
| `/quit` | 退出 |

例如：`/goal 修复当前项目的测试，直到测试命令退出码为 0，并给出验证证据`。主模型停止调用工具后，独立判断器检查当前对话；证据不足则继续。后台任务未完成时先等待，不提前判断。调用失败或达到上限不会被标记为成功，目标在当前会话中保留。

普通返回值：`allow` 表示当前轮结束；`achieved` 表示目标判断通过；`defer` 表示等待后台结果；`limit` 表示达到自动执行限制；`failed` 表示判断为无法完成；`error` 表示执行或判断异常。单次模式成功返回退出码 0，任务失败/未完成返回 1，配置错误返回 2，中断返回 130。

## 工作区数据

以下内容写入 `--workspace` 指定目录，而不是固定写入程序安装目录：

| 路径 | 内容 |
| --- | --- |
| `.tasks/` | 任务、依赖和认领状态 |
| `.memory/` | 长期记忆及索引 |
| `.mailboxes/` | 团队消息 |
| `.worktrees/` | 任务关联的 Git 工作目录 |
| `.transcripts/` | 压缩前的对话归档 |
| `.task_outputs/tool-results/` | 较大的工具结果 |
| `.runtime/` | 真实工作流快照、结果、journal 和锁 |
| `.runtime/demo/` | 离线演示产物 |
| `.scheduled_tasks.json` | 持久定时任务 |

内置四个课程技能：`agent-builder`、`code-review`、`mcp-builder`、`pdf`。可在目标工作区 `skills/<name>/SKILL.md` 添加技能，同名定义覆盖内置技能；完整正文通过 `load_skill` 按需加载。技能文本不等于其依赖工具已经安装。

## 测试和边界

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
```

此次验收使用模拟模型和临时工作区，包括真实 PowerShell 执行与跨进程文件锁。验证范围与结果见 [验收记录](docs/verification.md)。

- MCP 目前仅有课程的进程内 `docs` / `deploy` **模拟服务**，返回示例数据；尚未实现真实 stdio/HTTP transport（传输层）。
- 权限检查和文件路径边界属于应用层保护，**不提供操作系统级沙箱**；批准的 Shell 命令可以访问宿主资源。Shell 每次执行前确认，异步线程拒绝需要交互批准的命令。
- 团队分工确认主要继承课程的系统提示约束；未实现独立、持久的用户授权账本。无需并行的任务优先使用主 Agent。
- 定时器仅在交互进程运行时触发，按本机本地时间计算；未运行期间不会提供系统级常驻调度。
- 工作流可用 `Workflow(name, args, resume_from_run_id)` 续跑；普通聊天、队友上下文和当前 Goal 不会在退出后整体恢复。
- 运行源码按 `core/`、`llm/`、`tools/`、`mechanisms/`、`infrastructure/` 组织；旧集中运行时已迁出。组件通过普通导入和显式依赖组装，未引入额外 Agent 编排框架。
