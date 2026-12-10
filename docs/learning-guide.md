# Python Agent 学习路线

建议先运行每个离线示例，再打开对应正式实现。示例固定模型响应，目的是看清状态怎样流动；真实模型的任务完成能力需要单独验证。

所有命令在项目根执行，使用 `.\.venv\Scripts\python.exe -m examples.<模块名>`。不需要配置 `.env`，不调用真实 API。需要文件的示例使用临时目录，详见 [示例索引](../examples/README.md)。

## 1. 先理解一个完整回合

运行 `.\.venv\Scripts\python.exe -m examples.basic_loop`，阅读 [Agent loop](mechanisms/agent_loop.md)。沿 `AgentSession.submit()` → `AgentLoop.run()` → 模型响应 → 工具执行 → 配对结果 → 下一次模型调用 → `TurnResult` 追踪。

先回答三个问题：谁保存历史？模型是否直接执行函数？`tool_use_id` 为什么必须与调用编号一致？然后阅读 [`core/models.py`](../src/python_agent/core/models.py)，区分 `ToolCall`、`ModelResponse`、`SessionState` 和 `TurnResult`。

## 2. 明确工具与权限边界

| 顺序 | 学习材料 | 示例模块 | 重点 |
| --- | --- | --- | --- |
| 1 | [tools](mechanisms/tools.md) | [`tool_use`](../examples/tool_use.py) | 函数、schema、注册表、统一执行器 |
| 2 | [permissions](mechanisms/permissions.md) | [`permissions`](../examples/permissions.py) | 宿主审批、路径校验、异步拒绝 |
| 3 | [hooks](mechanisms/hooks.md) | [`hooks`](../examples/hooks.py) | 回调、短路返回、生命周期 |
| 4 | [todos](mechanisms/todos.md) | [`todos`](../examples/todos.py) | 会话局部状态与输入校验 |
| 5 | [skills](mechanisms/skills.md) | [`skills`](../examples/skills.py) | 目录摘要、按需加载、优先级 |

观察同一工具如何同时拥有描述和 Python 处理函数，以及直接调用处理函数为何会绕开执行器的权限钩子。当前路径边界和拒绝词策略不等于完整安全沙箱。

## 3. 扩展执行与上下文能力

| 学习材料 | 示例模块 | 重点 |
| --- | --- | --- |
| [subagents](mechanisms/subagents.md) | [`subagents`](../examples/subagents.py) | 独立消息历史、共享工具、最终摘要 |
| [background](mechanisms/background.md) | [`background`](../examples/background.py) | 线程、锁、任务编号、通知消费 |
| [context](mechanisms/context.md) | [`context`](../examples/context.py) | 输出落盘、配对裁剪、有限可信摘要 |
| [MCP](mechanisms/mcp.md) | [`mcp`](../examples/mcp.py)、[`mcp_external`](../examples/mcp_external.py) | 动态工具注册、宿主权限和真实 stdio / Streamable HTTP 连接 |
| [LLM Protocol](mechanisms/llm_protocol.md) | [`openai_protocol`](../examples/openai_protocol.py) | 双协议适配、消息翻译、思考内容回传 |
| [Responses](mechanisms/responses.md) | [`responses_protocol`](../examples/responses_protocol.py) | 项目列表、call_id、推理项目回放 |
| [usage](mechanisms/usage.md) | [`usage`](../examples/usage.py) | 请求边界、缓存计量、Decimal 费用、账本查询 |
| [web](mechanisms/web.md) | [`web`](../examples/web.py) | 工具调用独立服务、搜索来源、公开网页获取、插件费用 |
| [Tavily](mechanisms/web.md) | [`tavily`](../examples/tavily.py) | 搜索后端切换、服务credits、跨币种费用分离 |
| [recovery](mechanisms/recovery.md) | [`recovery`](../examples/recovery.py) | 调用重试、退避、备用模型 |

区分两种隔离：子 Agent 只隔离消息历史，临时目录隔离示例数据；两者都不提供操作系统安全沙箱。上下文归档和重试也不能自动恢复重启后的整个会话。

## 4. 学习跨回合状态与协作

| 学习材料 | 示例模块 | 重点 |
| --- | --- | --- |
| [memory](mechanisms/memory.md) | [`memory`](../examples/memory.py) | 存储、检索、合并；记忆是参考数据 |
| [goals](mechanisms/goals.md) | [`goals`](../examples/goals.py) | 完成条件、独立判断、允许或阻止停止 |
| [tasks](mechanisms/tasks.md) | [`tasks`](../examples/tasks.py) | 持久任务、依赖与所有权 |
| [teams](mechanisms/teams.md) | [`teams`](../examples/teams.py) | 邮箱、队友生命周期、审批和关机协议 |
| [scheduler](mechanisms/scheduler.md) | [`scheduler`](../examples/scheduler.py) | 到期检查与投递确认 |
| [workflow](mechanisms/workflow.md) | [`workflow`](../examples/workflow.py) | 显式步骤、验证、journal、缓存续跑 |
| [worktrees](mechanisms/worktrees.md) | [`worktrees`](../examples/worktrees.py) | Git 工作目录绑定与任务隔离 |

这里重点观察哪些状态只在内存里，哪些会持久化，失败时如何释放或保留。Todo、任务图、Goal 和工作流各有不同职责：清单表达进度，任务图安排依赖，Goal 判断完成，工作流约束步骤。

## 5. 回到正式组装

运行 `.\.venv\Scripts\python.exe -m examples.full_agent`，阅读 [`bootstrap.py`](../src/python_agent/bootstrap.py) 如何建立显式组件对象，再阅读 [`core/session.py`](../src/python_agent/core/session.py) 与 [`core/loop.py`](../src/python_agent/core/loop.py)。

Agent Engineering（Agent 工程）的关键是让模型决策、工具副作用、授权、状态和失败恢复各有明确边界。尝试只替换一个依赖，例如给假模型增加工具失败响应，观察后续历史；不用为理解循环就接入真实 API。

若要修改机制，先查看该机制文档中的边界，再运行对应示例和相关测试。项目整体验证命令、实际覆盖范围和未验证部分见 [verification](verification.md)。
