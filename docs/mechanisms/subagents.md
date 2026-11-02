# Subagents（子 Agent）

## 目的

让一个明确子任务使用独立消息历史完成探索，主 Agent 接收最终摘要，减少主对话中的中间过程。

## 实际入口

[`mechanisms/subagents.py`](../../src/python_agent/mechanisms/subagents.py)：`SubagentRunner.run()` 执行循环，`tools()` 暴露 `task`。依赖 `ModelClient`、`ToolRegistry`、`ToolExecutor` 与 `Workspace`。

## 数据流

`task(description)` → 创建新的 `messages` → 调用模型 → 若有工具调用，经共享执行器执行并逐个返回配对结果 → 再调用模型 → 无工具调用时返回最终文本。超过 `max_turns` 或收到 `stop_event` 时返回相应说明。

## Python 学习点

局部列表提供对话状态隔离；构造函数注入依赖；有限 `for` 循环约束执行轮数；列表推导构造 `tool_result`。这个简化循环适合先读懂主 Agent 循环的核心结构。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.subagents
```

[`subagents.py`](../../examples/subagents.py) 使用 `FakeModel` 的两次固定响应：先读取临时证据文件，再返回摘要；检查第二次模型调用中包含正确配对的工具结果。

## 边界

消息历史独立，文件系统和传入工具仍共享，不是进程或安全隔离。运行是同步调用，也不等同 [teams](teams.md) 的长驻协作。系统提示要求不再生成子 Agent，实际能否调用某工具仍取决于传入注册表；不能把提示词当作权限强制措施。
