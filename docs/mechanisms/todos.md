# Todos（会话清单）

## 目的

让 Agent 显式列出当前对话的工作进度，帮助长任务保留下一步。清单只在当前服务实例内保存。

模型按需调用 `todo_write`。主循环完成一批工具调用后，直接回传工具结果。工具调用次数不会触发用户角色的待办提醒。

## 实际入口

[`mechanisms/todos.py`](../../src/python_agent/mechanisms/todos.py)：`TodoList.write()` 校验并整体替换，`items` 保存内容，`tools()` 暴露 `todo_write`。

## 数据流

模型生成 `todo_write` → 执行器传入 `todos` → 校验列表及每项 `content/status` → 复制字典保存 → 返回 JSON 字符串。状态取 `pending`、`in_progress`、`completed`。兼容 JSON 数组字符串，也使用 `ast.literal_eval()` 解析简单 Python 字面量。

## Python 学习点

遍历校验先于状态替换，避免错误输入留下半份清单；`dict(item)` 复制每个条目；`json.dumps(..., ensure_ascii=False)` 保留中文显示。`literal_eval` 不像 `eval` 那样执行任意表达式。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.todos
```

[`todos.py`](../../examples/todos.py) 先通过正式工具写入两个条目，再整体更新为完成状态并检查 `items`。

## 边界

没有持久化、依赖关系、所有权或跨进程锁。重新创建 `TodoList` 就得到空清单。需要可持续执行的任务图时，继续学习 [tasks](tasks.md)；清单状态也不能替代真实验证证据。
