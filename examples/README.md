# 离线学习示例

执行位置为项目根 `D:\codex-pj\python_agent\python_agent`，使用项目虚拟环境：

```powershell
.\.venv\Scripts\python.exe -m examples.basic_loop
```

这些示例直接复用 `src/python_agent/` 的正式组件，不读取 `.env`、不使用真实 API key、不联网。需要文件的示例使用 `TemporaryDirectory`，结束后自动清理；打印的临时文件路径仅在示例运行期间有效。`_support.py` 提供符合正式模型接口的固定响应，用来观察数据流，而非评估模型能力。不要直接执行 `python examples/xxx.py`，模块运行方式能保持包导入一致。

| 模块 | 观察重点 | 说明 |
| --- | --- | --- |
| [`basic_loop`](basic_loop.py) | 最小会话与工具结果配对 | [Agent loop](../docs/mechanisms/agent_loop.md) |
| [`tool_use`](tool_use.py) | 注册、执行、文件工具 | [tools](../docs/mechanisms/tools.md) |
| [`repo_map`](repo_map.py) | 本地 Python 文件、定义和行号索引 | [代码库地图](../docs/mechanisms/repo_map.md) |
| [`project_overview`](project_overview.py) | 首次采集、修改 README 后刷新、普通请求使用最新概览 | [项目概览](../docs/mechanisms/project_overview.md) |
| [`permissions`](permissions.py) | 路径、拒绝词、交互拒绝 | [permissions](../docs/mechanisms/permissions.md) |
| [`hooks`](hooks.py) | 执行前后回调及阻断 | [hooks](../docs/mechanisms/hooks.md) |
| [`todos`](todos.py) | 会话内清单整体更新 | [todos](../docs/mechanisms/todos.md) |
| [`skills`](skills.py) | 工作区技能目录、按需加载与刷新 | [skills](../docs/mechanisms/skills.md) |
| [`subagents`](subagents.py) | 独立消息历史与摘要返回 | [subagents](../docs/mechanisms/subagents.md) |
| [`background`](background.py) | 任务编号与完成通知 | [background](../docs/mechanisms/background.md) |
| [`execution_receipts`](execution_receipts.py) | 真实本地进程、失败回执和重新验收 | [执行与验收](../docs/mechanisms/verification.md) |
| [`repetition`](repetition.py) | 无变化失败复用、显式重跑和宿主提示 | [重复工具观察](../docs/mechanisms/repetition.md) |
| [`context`](context.py) | 输出保存与对话摘要 | [context](../docs/mechanisms/context.md) |
| [`mcp`](mcp.py) | 模拟工具发现和权限 | [MCP](../docs/mechanisms/mcp.md) |
| [`mcp_local`](mcp_local.py) | 真实 stdio 子进程、只读文档搜索和终端追踪 | [MCP](../docs/mechanisms/mcp.md) |
| [`mcp_external`](mcp_external.py) | 离线解释天气代码，可显式连接真实天气、Microsoft Learn、Context7 或高德地图 | [MCP](../docs/mechanisms/mcp.md#离线示例) |
| [`openai_protocol`](openai_protocol.py) | 离线演示 OpenAI 协议的消息翻译，不联网 | [LLM Protocol](../docs/mechanisms/llm_protocol.md) |
| [`responses_protocol`](responses_protocol.py) | Responses 工具和推理项目回放，不联网 | [Responses](../docs/mechanisms/responses.md) |
| [`usage`](usage.py) | 临时账本、缓存 token 与人民币费用，不联网 | [usage](../docs/mechanisms/usage.md) |
| [`web`](web.py) | MiMo模拟搜索、模拟网页、插件费用，不联网 | [web](../docs/mechanisms/web.md) |
| [`tavily`](tavily.py) | 独立搜索服务、credits/USD计量，不联网 | [web](../docs/mechanisms/web.md) |
| [`centralized_storage`](centralized_storage.py) | 按工作区集中保存追踪和模拟用量 | [集中存储](../docs/mechanisms/centralized_storage.md) |
| [`conversation_sessions`](conversation_sessions.py) | 模拟两次启动、续接及按轮回看 | [普通会话](../docs/mechanisms/conversation_sessions.md) |
| [`conversation_context`](conversation_context.py) | 终端补充说明、记忆排除、按问答重建与首次新回复前的续接 | [上下文管理](../docs/mechanisms/context.md) |
| [`terminal_trace`](terminal_trace.py) | 实时命令输出、审批和离线历史查询 | [终端执行追踪](../docs/mechanisms/terminal_trace.md) |
| [`recovery`](recovery.py) | 重试与备用模型 | [recovery](../docs/mechanisms/recovery.md) |
| [`memory`](memory.py) | 人工新增、自动更正、停用恢复、召回排除与合并 | [工作区记忆](../docs/mechanisms/memory.md) |
| [`goals`](goals.py) | 完成条件与停止判断 | [goals](../docs/mechanisms/goals.md) |
| [`tasks`](tasks.py) | 持久任务与依赖 | [tasks](../docs/mechanisms/tasks.md) |
| [`teams`](teams.py) | 邮箱、协作与协议 | [teams](../docs/mechanisms/teams.md) |
| [`scheduler`](scheduler.py) | 到期任务投递 | [scheduler](../docs/mechanisms/scheduler.md) |
| [`workflow`](workflow.py) | 固定工作流与执行日志 | [workflow](../docs/mechanisms/workflow.md) |
| [`worktrees`](worktrees.py) | 临时 Git 工作区 | [worktrees](../docs/mechanisms/worktrees.md) |
| [`full_agent`](full_agent.py) | 正式会话组装多个机制 | [学习路线](../docs/learning-guide.md) |

其余模块只需替换命令末尾，例如：

```powershell
.\.venv\Scripts\python.exe -m examples.context
.\.venv\Scripts\python.exe -m examples.full_agent
```

注意实际边界：`background` 使用正式后台管理器与假 Shell，不执行命令；`mcp` 只连接进程内模拟服务，没有真实远程检索或部署；`worktrees` 在临时仓库运行本地 Git，需要已安装 Git。`full_agent` 展示机制协同，不保证覆盖全部高级能力。更多顺序和阅读问题见 [学习路线](../docs/learning-guide.md)。
