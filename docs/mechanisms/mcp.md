# MCP（模型上下文协议）工具适配

## 目的

学习外部风格工具描述如何进入宿主注册表：发现工具、转换名称和 schema、挂接处理函数，并由宿主决定权限。当前实现只有进程内模拟服务。

## 实际入口

[`mcp/adapter.py`](../../src/python_agent/mechanisms/mcp/adapter.py)：`MCPManager.connect()`、`tools()`、`normalize_name()`；[`mcp/client.py`](../../src/python_agent/mechanisms/mcp/client.py)：`MCPClient.call_tool()`；[`mcp/mock_servers.py`](../../src/python_agent/mechanisms/mcp/mock_servers.py)：固定 `docs/deploy` 数据。

## 数据流

`connect_mcp(name)` → 调用宿主注册的 factory（工厂函数）→ 发现工具 → 转为 `mcp__server__tool` 名称 → 检查名称冲突、长度和对象 schema → 批量注册 `Tool` → 写入宿主权限策略。之后工具执行仍经过 `ToolExecutor` 和 `PermissionPolicy`。模拟只读工具白名单可自动允许，其余默认审批。

## Python 学习点

`bind_handler(client, tool_name)` 工厂函数为每个工具创建独立闭包，固定服务端和工具路由，避免循环变量晚绑定，也避免模型参数覆盖固定路由。返回的 handler 只接收工具业务参数。批量注册前先完整校验，降低部分注册风险。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.mcp
```

[`mcp.py`](../../examples/mcp.py) 接入进程内 `docs/deploy` 模拟对象，搜索固定数据，并用固定回答 `n` 拒绝模拟部署工具。

## 边界

没有实现真实 stdio/HTTP transport（传输层）、协议握手、远程连接或认证；这里的 `MCPClient` 是本地适配对象。搜索结果、版本与部署状态都是固定演示文本，不能用于判断真实服务。服务端工具说明不具有授权效力；当前白名单基于受信宿主定义，也不应原样套用到未知远程服务。
