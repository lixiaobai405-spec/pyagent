# Permissions（权限）

## 目的

在工具执行之前应用宿主策略，避免把模型生成的调用当作用户授权。审批属于执行链，不能只依赖提示词。

## 实际入口

[`mechanisms/permissions.py`](../../src/python_agent/mechanisms/permissions.py) 的 `PermissionPolicy.check()` 检查调用，`_approve()` 协调终端确认；[`console.py`](../../src/python_agent/infrastructure/console.py) 的 `ConsoleBroker.ask()` 串行读取输入；[`workspace.py`](../../src/python_agent/infrastructure/workspace.py) 的 `Workspace.resolve()` 检查路径。

## 数据流

将 `policy.check` 注册到 `HookRegistry.register("PreToolUse", policy.check)`。`ToolExecutor.execute()` 先触发钩子；返回非空字符串代表阻止执行。文件调用检查工作区路径；Shell 检查有限拒绝词并逐条询问；动态 MCP 工具读取宿主设置的 `mcp_policies`，未明确允许时询问。异步线程不能交互审批，会直接拒绝。

## Python 学习点

绑定方法可以作为回调；`None` 表示继续，字符串表示拒绝原因；`threading.current_thread()` 区分主线程。策略依赖 `Workspace` 和 `ConsoleBroker`，测试可注入固定答复，无须真的询问用户。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.permissions
```

[`permissions.py`](../../examples/permissions.py) 验证越界文件路径、拒绝词和固定回答 `n` 的审批。示例没有注册 Shell 工具，也不会执行任何命令。

## 边界

拒绝词检查是简单字符串匹配，既不能覆盖所有危险命令，也可能误拦截。路径检查和终端审批不等于操作系统隔离；直接调用工具函数会绕过执行器的钩子。MCP 只读白名单由宿主代码定义，服务端描述不能自行授权。
