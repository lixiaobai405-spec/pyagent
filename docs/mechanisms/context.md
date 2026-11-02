# Context（上下文）

## 目的

对话变长时，优先保存并裁剪工具结果；仍超预算时才调用模型摘要，尽量保留当前请求和执行证据。

## 实际入口

- [`context/compaction.py`](../../src/python_agent/mechanisms/context/compaction.py)：`ContextManager.prepare()`、`compact()`、`reactive_compact()`。
- [`context/budget.py`](../../src/python_agent/mechanisms/context/budget.py)：`ContextBudget.tool_result_budget()`、`snip_compact()`、`micro_compact()`、`fit_tool_results()`。
- [`context/outputs.py`](../../src/python_agent/mechanisms/context/outputs.py)：`ToolOutputStore` 保存输出，`TranscriptStore.write()` 归档原始消息。

## 数据流

发送模型前 `prepare(messages, active_request)` 原地调整消息：限制最新工具结果总量 → 长对话中段归档 → 替换较早且已消费的工具结果 → 必要时进一步预览 → 仍超预算则生成摘要。归档和裁剪处理工具调用与结果相邻配对；`compact()` 显式保留权威请求，并把模型摘要标记为不可信参考。上下文超长错误时，可走 `reactive_compact()`，保留近期消息并尝试摘要早期消息。

## Python 学习点

`messages[:] = ...` 保持外部列表引用；序列化字符数估算预算；`Path` 与 JSONL 保存可追溯数据。摘要模型通过依赖注入替换，裁剪逻辑本身可确定性执行。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.context
```

[`context.py`](../../examples/context.py) 将旧工具结果保存到临时 `.task_outputs`，再使用固定假模型摘要，检查临时 `.transcripts` 归档。

## 边界

预算是 JSON 字符数估算，不是模型精确 token（词元）计数。模型摘要可能丢失事实，不能作为新授权。落盘归档用于追溯，不等于自动恢复整个会话；重启后的导入、权限和执行状态需要额外恢复逻辑。真实摘要会产生额外模型调用，本示例完全离线。
