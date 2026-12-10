# Permissions（权限）

## 目的

在工具执行之前应用宿主策略，避免把模型生成的调用当作用户授权。审批属于执行链，不能只依赖提示词。

## 实际入口

[`mechanisms/permissions.py`](../../src/python_agent/mechanisms/permissions.py) 的 `PermissionPolicy.check()` 检查调用，`_approve()` 协调终端确认；[`console.py`](../../src/python_agent/infrastructure/console.py) 的 `ConsoleBroker.ask()` 串行读取输入；[`workspace.py`](../../src/python_agent/infrastructure/workspace.py) 的 `Workspace.resolve()` 检查路径。

## 数据流

`ToolExecutor.execute()` 先检查宿主权限，再触发其他 `PreToolUse` 钩子。普通模式下，显式路径允许读取外部文件，写入按工作区检查，用户数据目录受保护。普通模式的 MCP 依据 `mcp_policies` 决定审批。Shell 在审批前检查命令参数和适用的拒绝规则。

带 `arguments` 的单程序调用按实际程序、参数列表和工作目录应用 Shell 权限。`verify_project` 按配置展开到同一条执行和审批路径。`wait_background` 只读取会话已派发任务的状态。

## 选择审批方式

在前台交互终端输入 `/permissions` 打开数字菜单。输入编号并按 Enter 确认，空回车取消。也可直接输入 `/permissions ask`、`/permissions rules`、`/permissions no-prompt` 或 `/permissions full-access`。

| 模式 | 主会话 Shell 行为 |
| --- | --- |
| `ask` | 默认逐条询问，输入 `y` 批准本次。 |
| `rules` | 询问时输入 `a` 批准并记住该工作目录下的完整命令。后续在同一目录执行相同命令时自动放行。 |
| `no-prompt` | 通过宿主检查的 Shell 调用直接前台执行或派发到后台，适用于用户轮次和同一主会话自动启动的事件轮。 |
| `full-access` | 同一 Agent Home 下所有会话免除 Shell 和已接入 MCP 工具的 pyagent 审批，文件工具可写入当前系统账号有权限的路径。 |

`full-access` 保存在 Agent Home 的 `permissions.json` 中。开启后，使用相同 Agent Home 的已打开会话在下次检查权限时应用，新建、续接和切换模型创建的会话也应用。选择其他模式会全局关闭完全访问，其他已打开会话恢复此前的普通模式。普通模式及授权规则属于当前运行会话，新会话从 `ask` 开始。

完全访问沿用操作系统账户权限和外部 MCP 服务自身的鉴权。Shell 仍校验参数类型和隐藏控制字符。普通模式需要人工审批而输入通道不可用时，追踪记录 `approval_unavailable`。完全访问自动放行时，追踪标记 `full-access`。

## Python 学习点

绑定方法可以作为回调；`None` 表示继续，字符串表示拒绝原因；`threading.current_thread()` 区分主线程。策略依赖 `Workspace` 和 `ConsoleBroker`，测试可注入固定答复，无须真的询问用户。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.permissions
```

[`permissions.py`](../../examples/permissions.py) 在临时目录演示外部读取、普通模式拒绝外部写入、完全访问的全局切换，以及模拟 MCP 免审批。

## 边界

拒绝词检查是简单字符串匹配，既不能覆盖所有危险命令，也可能误拦截。路径检查和终端审批不等于操作系统隔离；直接调用工具函数会绕过执行器的钩子。MCP 只读白名单由宿主代码定义，服务端描述不能自行授权。
