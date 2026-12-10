# 0036 · 工作区外读取与全局完全访问

普通模式支持通过显式外部路径读取、搜索和查找文件。启用 `/permissions full-access` 后，同一 Agent Home 下的所有会话可用当前操作系统账户权限写入外部路径，并免除 Shell 和已接入 MCP 工具在 pyagent 中的审批。切换到其他模式可全局撤销完全访问。

离线验收 99 项通过，已有的实体键盘手动用例跳过。用两个临时工作区验证已打开会话、重开的 CLI 和独立 Python 进程读取同一开关。跨目录读写、Shell 在临时目录写入、模拟 MCP 无审批及撤销后的拒绝行为均通过。权限离线示例、源码编译及差异检查通过。

[权限用法](../mechanisms/permissions.md#选择审批方式) · [实施计划](../superpowers/plans/2026-12-08-global-full-access.md)
