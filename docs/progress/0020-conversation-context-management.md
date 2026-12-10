# 0020 · 会话上下文管理

**完成范围**　交互 `/context set/show/clear` 管理补充说明，已保存会话可续接设置，临时会话退出后清除。`/context memory list/exclude/restore` 管理当前保存会话的召回。`/context rebuild` 本地预览所选问答、来源、说明和排除，确认后在同工作区用当前模型创建新会话。原会话历史和追踪可回查。重建起点保存后可立即通过 `open` 或 `continue` 续接。

**阶段验证**　实施前相关基线 48 项通过。存储与并发租约 54 项通过，命令和模型请求 52 项通过，重建与启动交接 57 项通过，扩展回归 87 项通过。测试覆盖启动失败、写锁被占用、预览后的事件与排除变化、原会话继续使用、新 ID 在提交前保持不可见等场景。

**最终验收**　项目 `.venv` 全量离线测试 **785 项通过，103.28 秒**。源码编译、CLI 帮助和 `examples.conversation_context` 通过，差异及相对链接已检查。测试与示例使用系统临时目录和模拟模型，本机正式数据目录继续解析为 `D:\.pyagent`。

**运行边界**　交接前先启动暂存目标的调度与事件线程，两者保持暂停直至发布成功并完成旧会话关闭。逐条记忆排除作用于会话自动召回，工作区自动提取与整理继续运行。模型请求及相关过滤在本轮以模拟响应验收。

[机制与用法](../mechanisms/context.md) · [会话续接](../mechanisms/conversation_sessions.md) · [正式设计](../superpowers/specs/2026-12-05-conversation-context-management-design.md) · [实施计划](../superpowers/plans/2026-12-06-conversation-context-management.md) · [验收记录](../verification.md#会话上下文管理2026-12-06)
