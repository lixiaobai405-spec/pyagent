# 0.2.0 机制拆分验收记录

日期：2026-11-02。项目：`D:\codex-pj\python_agent\python_agent`。

初版记录另存于 [历史验收](history/2026-11-02-initial-verification.md)。当前源码按 [架构说明](architecture.md) 拆分，学习入口见 [学习路线](learning-guide.md)。

本文主体是 0.2.0 机制拆分验收；文末另附 OpenAI 协议适配验收，其中包含一次真实模型调用。因此前文的“未调用真实模型 API”“未产生真实 API 费用”等表述只适用于机制拆分验收本身。

## 环境与范围

- Windows、PowerShell 7、项目独立 `.venv`、Python 3.13.9。
- `uv.lock` 固定依赖，anthropic 2.3.0；包版本更新为 0.2.0。
- 模型任务使用 FakeModel/FakeClient/MockAgentRunner；真实 SDK 仅测试客户端构造，不发模型请求。
- 真实 Shell 测试只执行临时工作区命令；Git worktree 验证和示例仅使用自行创建的临时仓库与合成提交。
- 本节（0.2.0 机制拆分验收）未读取真实 `.env` 值、未调用真实模型 API、未连接真实 MCP、未提交或推送项目代码；真实调用记录见文末 OpenAI 协议验收。

## 已执行结果

| 检查 | 结果 |
| --- | --- |
| 源码环境 `python -m pytest -q` | **150 passed in 16.29s** |
| `python -m compileall -q src examples` | 通过 |
| 原行为回归迁移 | 初版 49 项测试的对应行为保留，改用公开组件接口 |
| 全部学习示例 | 19 个均通过；子进程禁止外部 socket 连接，仅允许 Windows asyncio 内部 socketpair |
| 源码结构 | 78 个运行 Python 文件（含包入口，不含内置技能参考代码）；最大文件 211 行 |
| 中文机制材料 | 18 篇机制说明、学习路线、架构、示例索引齐全；30 份 Markdown 的本地链接检查通过 |
| `uv build --wheel` | 成功构建 `python_agent-0.2.0-py3-none-any.whl` |
| wheel 内容 | 包含新的机制目录与 4 个内置技能；不含旧 `python_agent/runtime/` |
| 第二隔离环境安装 wheel | 成功；实际导入路径为第二环境 `site-packages`，版本 0.2.0 |
| 项目外临时目录：wheel CLI help/demo/resume | 全部退出 0；demo completed；resume agents=0、tokens=0 |
| 第二环境全部测试 | **150 passed in 16.43s** |
| 原课程仓库 | `git status --short` 空；HEAD 仍为 `ce8f9f186058939da54c9d6fead78dfb5d0fd6c3` |

独立安装验证中，测试与示例文件由本地 checkout 提供，运行包来自 wheel；结构测试检查源码目录，行为测试使用已安装包。不是把测试、docs 或 examples 宣称为 wheel 自带资源。

离线演示首次显示 `status=completed agents=11 tokens=883`，数值来自模拟 runner；恢复显示 `agents=0 tokens=0`。该离线演示未产生真实 API 费用；真实调用与费用见文末 OpenAI 协议验收。

## 一键启动验证

`start.cmd` 与 `start.ps1` 未改写，实际复验：

- 从项目外目录运行 `start.cmd --help`：退出 0。
- `start.cmd --demo --workspace <含中文和空格的临时路径>`：completed，退出 0。
- `start.ps1 --resume --workspace <同一路径>`：缓存命中，退出 0。
- 显式指定不存在的配置文件，清除模型环境变量后启动：退出 2，保留配置提示；未发送模型请求。
- 将 PowerShell 脚本复制到缺少 `.venv` 的临时目录：退出 2，给出 README 环境指引。

本次未改写启动脚本；验收时的 SHA256：

```text
start.cmd  B67CE7E969E19E7EA015F98E4F2EE9AE390F51A6B25FBBF3C194C5ADF9BF4652
start.ps1  8FDB636E4DFA6575F38B4D49290683CA77AAE2B7D32C592B84D7B42F1AEBDE12
```

## 交叉审查与回归修复

独立审查分别核对机制拆分与代码质量，并与旧逻辑比较。最终定向复核 18 项通过，无剩余重要发现。

此次补充回归覆盖：

- 模拟 MCP 只读路由不能被模型额外参数改成写入路由；固定路由使用工厂闭包。
- 非截断工具轮恢复默认 max_tokens 预算。
- 历史压缩不导致本轮最终回答丢失。
- 停止前不确认尚未处理的持久一次性调度；失败时恢复交付。
- 调度指令保留在当前会话的有效请求中，跨回合 `/compact` 仍是权威输入。
- 持续截断和其他终止出口释放已完成任务的工作目录租约。
- 主/子 Agent 停止后不执行同响应后续工具；取消结果仍与 tool_use_id 配对，最后一轮返回 stopped。
- 审批后、Stop hook 后及 Goal 后检查停止，避免停止后开始新工具或辅助模型调用。

## 保留与未验证边界

任务、记忆、邮箱、定时和工作流的文件格式及稳定缓存键不变，无数据库迁移。旧源码与测试备份在本机 `.venv/refactor-baseline/`，已迁出的旧构建目录和缓存也归档在该处；不参与运行或发布。

本节未验证真实模型鉴权/模型权限/第三方协议兼容性和费用（OpenAI 协议的真实端点验证见文末）；MCP 仍仅模拟。未在 Linux/macOS 运行，未做断电恢复或生产负载验收。文件路径/权限层不是操作系统沙箱，普通聊天、队友和 Goal 不提供完整会话恢复；已开始的同步网络调用仍依赖 SDK 超时退出。

## OpenAI 协议适配验收记录

日期：2026-11-02。设计与计划见 [OpenAI 协议适配设计](superpowers/specs/2026-11-02-openai-protocol-design.md) 与 [实现计划](superpowers/plans/2026-11-02-openai-protocol.md)。

范围：新增 OpenAI Chat Completions 适配（`llm/openai.py`）、纯函数翻译层（`llm/translate.py`）、静态协议注册表（`llm/providers.py`）；`MODEL_PROTOCOL` 选择协议，默认 `anthropic`；新增中立变量 `LLM_MODEL` / `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_AUTH_TOKEN` 与 `LLM_KEEP_REASONING`，旧名继续可用。

| 检查 | 结果 |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q` | **199 passed**（含新增翻译层、适配器、注册表、配置、错误分类测试；终审修复后复跑） |
| `.\.venv\Scripts\python.exe -m compileall -q src` | 通过 |
| `.\.venv\Scripts\python.exe -m python_agent --demo` | `OFFLINE DEMO: status=completed`，退出 0 |
| 默认协议未配置真实凭据 | 退出 2，提示替换示例密钥，未发请求 |
| `tests/core/test_architecture.py` | 通过（无动态导入、无模块级可变全局） |

测试隔离说明：本文验收机器的宿主进程向子进程注入了含 `[::1]` 的 `NO_PROXY`，`httpx2` 会把它解析成非法代理挂载并在构造 SDK 客户端时抛 `InvalidURL`。`tests/conftest.py` 增加 autouse fixture，在测试进程内剔除带方括号的条目，使 3 个「真实 SDK 构造」测试可稳定通过。该处理只作用于测试进程，生产运行时仍完全按宿主环境行为，不是产品层规避。

真实联调（OpenAI 协议，DeepSeek 端点）：

```powershell
$env:MODEL_PROTOCOL="openai"; $env:LLM_BASE_URL="https://api.deepseek.com"; $env:LLM_MODEL="deepseek-flash"
.\.venv\Scripts\python.exe -m python_agent --no-memory --max-turns 6 "读取 README.md 的前 10 行，然后用一句话告诉我这个项目是什么"
```

结果：退出码 0，发生一次 `read_file` 工具调用，输出正确概述。DeepSeek 在带 `tools` 的请求中缺少历史 `reasoning_content` 会返回 400，本次「工具调用 → 结果 → 最终回答」多轮链路成功，说明思考内容回传生效。该次调用产生真实 token 费用，未记录具体金额。

未验证：Anthropic 协议的真实端点调用（实现未改动，由既有测试覆盖）、OpenAI 官方端点、流式输出、图片/文档内容块，以及 `max_completion_tokens` 之外的服务端参数差异。
