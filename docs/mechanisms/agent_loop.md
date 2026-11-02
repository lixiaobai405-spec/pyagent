# Agent loop（Agent 循环）

## 目的

主循环安排“模型决策 → 工具执行 → 结果反馈 → 再决策”的顺序。模型输出文字或结构化调用，Python 负责授权、执行、记录状态和决定是否继续。

## 实际入口

- [`session.py`](../../src/python_agent/session.py)：稳定公开入口 `AgentSession(settings, model=...)`。
- [`core/session.py`](../../src/python_agent/core/session.py)：`submit()`、`poll_events()`、`close()` 管理历史、锁与生命周期。
- [`core/loop.py`](../../src/python_agent/core/loop.py)：`AgentLoop.run()` 安排每轮，`_execute_calls()` 配对工具结果。
- [`core/models.py`](../../src/python_agent/core/models.py)：`ToolCall`、`ModelResponse`、`SessionState`、`TurnResult`。
- [`bootstrap.py`](../../src/python_agent/bootstrap.py)：`create_components()` 显式构建依赖图，组件可通过 `session.components` 查看。

## 数据流

1. `submit(query)` 处理斜杠命令，更新当前请求，触发提交钩子并追加用户消息。
2. 循环先注入后台、调度与团队事件，再准备上下文和系统提示。
3. 通过恢复策略调用模型，累计当前主循环调用的 token（词元）统计。
4. 有工具调用时逐项经统一执行器执行，追加包含 `tool_use_id` 的结果消息，然后继续。即使工具失败也需要返回配对结果。
5. 无工具调用时触发停止钩子，并由 Goal 控制器判断能否停止；获准后执行回合收尾并返回 `TurnResult`。

达到 `max_turns`、收到停止事件或模型调用失败会返回相应状态。输出达到 `max_tokens` 和上下文过长有各自有限的恢复路径；具体见 [recovery](recovery.md) 与 [context](context.md)。

## Python 学习点

通过构造函数注入模型和服务，避免模块全局变量；`SessionState` 集中保存可变会话数据；锁串行保护同一会话入口；上下文管理器 `with` 保证退出时清理后台资源。模型接口由 [`llm/client.py`](../../src/python_agent/llm/client.py) 的 `ModelClient` 定义，可在离线测试中替换。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.basic_loop
.\.venv\Scripts\python.exe -m examples.full_agent
```

[`basic_loop.py`](../../examples/basic_loop.py) 使用正式会话读取临时文件，再返回固定答案，检查调用与结果编号。预期历史角色为 `user, assistant, user, assistant`，模型调用两次。`status=allow` 表示停止控制器允许本回合结束。

[`full_agent.py`](../../examples/full_agent.py) 使用同一会话串起技能、Todo、进程内模拟 MCP、文件写入回读与后置钩子。模型所有响应由 `FakeModel` 预设，不联网。

## 边界

`allow` 不是独立正确性证明；未设置 Goal 时允许正常停止。完成情况仍需要文件、测试或其他证据。主循环有轮数限制，不能据此保证任意任务完成。`history` 是内存消息列表，不是自动持久恢复机制；会话关闭会清理所拥有的服务，但不会撤销已经发生的工具副作用。辅助模型调用与完整费用账单需另行统计。
