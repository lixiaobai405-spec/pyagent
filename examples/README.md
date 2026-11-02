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
| [`permissions`](permissions.py) | 路径、拒绝词、交互拒绝 | [permissions](../docs/mechanisms/permissions.md) |
| [`hooks`](hooks.py) | 执行前后回调及阻断 | [hooks](../docs/mechanisms/hooks.md) |
| [`todos`](todos.py) | 会话内清单整体更新 | [todos](../docs/mechanisms/todos.md) |
| [`skills`](skills.py) | 摘要目录与按需加载 | [skills](../docs/mechanisms/skills.md) |
| [`subagents`](subagents.py) | 独立消息历史与摘要返回 | [subagents](../docs/mechanisms/subagents.md) |
| [`background`](background.py) | 任务编号与完成通知 | [background](../docs/mechanisms/background.md) |
| [`context`](context.py) | 输出保存与对话摘要 | [context](../docs/mechanisms/context.md) |
| [`mcp`](mcp.py) | 模拟工具发现和权限 | [MCP](../docs/mechanisms/mcp.md) |
| [`openai_protocol`](openai_protocol.py) | 离线演示 OpenAI 协议的消息翻译，不联网 | [LLM Protocol](../docs/mechanisms/llm_protocol.md) |
| [`recovery`](recovery.py) | 重试与备用模型 | [recovery](../docs/mechanisms/recovery.md) |
| [`memory`](memory.py) | 长期记忆存储与检索 | [memory](../docs/mechanisms/memory.md) |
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
