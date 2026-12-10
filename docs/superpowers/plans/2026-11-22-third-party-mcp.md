# Third-Party MCP Implementation Plan

**目标** 在 Python Agent 中手动连接 IBM 天气和 Microsoft Learn，执行只读工具并用终端追踪验证。

**架构** 在现有 SDK 客户端中复用连接生命周期。IBM 天气由项目虚拟环境启动子进程，Microsoft Learn 使用官方 HTTPS 端点。宿主以白名单限定可见工具，参数定义来自服务器的 `tools/list`。

- [x] 为天气提供可选的锁定依赖，复用 `stdio` 本地进程清理并添加流式 HTTP 传输。
- [x] 用 `/mcp connect`、`/mcp list` 和 `/mcp disconnect` 管理两个服务，将结果交给同一个工具执行器和终端追踪。
- [x] 通过离线测试及示例验证注册、只读边界、工具目录刷新、超时和关闭。全量 377 项测试通过。
- [x] 通过交互式 CLI 验证连接、查询状态和断开。通过 `examples.mcp_external --live` 验证实际天气、微软文档和代码示例。会话退出后无天气子进程残留。
