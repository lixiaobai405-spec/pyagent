# Hooks（钩子）

## 目的

在固定生命周期位置插入策略或记录逻辑，减少主循环与具体扩展的耦合。权限检查就是 `PreToolUse` 的一个应用。

## 实际入口

[`mechanisms/hooks.py`](../../src/python_agent/mechanisms/hooks.py) 的 `HookRegistry.register()` 和 `trigger()`；[`tools/executor.py`](../../src/python_agent/tools/executor.py) 的 `ToolExecutor.execute()` 触发工具前后钩子。会话与循环使用 `UserPromptSubmit`、`Stop`，具体组装见 [`bootstrap.py`](../../src/python_agent/bootstrap.py)。

## 数据流

事件 → 按注册顺序执行 callback（回调）→ 第一个真值立即返回。`PreToolUse` 收到 `ToolCall`，返回拒绝说明可阻止执行；成功的工具调用后触发 `PostToolUse(call, result)`。观察型回调应返回 `None`，否则会提前停止后续回调。

## Python 学习点

字典保存事件到回调列表的映射；函数和绑定方法都是一等对象；短路返回实现可组合的拦截链。当前钩子同步执行，没有异步事件总线或后台队列。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.hooks
```

[`hooks.py`](../../examples/hooks.py) 用自定义纯函数工具记录执行前后事件，并阻止第二次调用；断言被阻止的调用没有产生 `PostToolUse`。

## 边界

`PostToolUse` 在普通执行中用于观察，其返回值不会改变已经发生的操作。被阻止、未知或抛异常的工具不会经过同一条成功后置路径。钩子自身运行在宿主进程，注册不可信 Python 代码会获得宿主权限。
