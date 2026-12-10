# 0011 · 高德地图与 Context7 MCP

**完成范围**　将 `amap_maps` 和 `context7` 接入官方 Streamable HTTP 端点。高德使用独立 Web 服务 Key，Context7 支持匿名或独立密钥。两个服务均通过工具白名单开放查询能力，密钥按目标服务隔离。

**验证结果**　2026-11-28 复跑全量 382 项测试通过。此前 Context7 已通过匿名真连验证 Click 库 ID、布尔选项示例和来源链接。高德通过离线集成测试，覆盖缺少密钥、请求传递、重定向拦截和断开。

**待验收**　按用户决定，暂缓高德真实查询，后续在确认免费额度及授权后进行。[MCP 接入说明](../mechanisms/mcp.md#连接高德地图和-context7) · [离线集成测试](../../tests/integration/test_external_mcp.py) · [在线示例入口](../../examples/mcp_external.py)。
