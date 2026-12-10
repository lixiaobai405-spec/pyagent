# 0016 · 会话追踪回查

**完成范围**　已保存聊天按提交顺序显示编号和轮次 ID。离线 `--sessions trace` 与会话内 `/trace session`、`/trace turn` 共用归属校验和追踪渲染，支持回查工具步骤、退出码和用量。明确归属于同一会话的未保存普通轮次可按 ID 回查。离线入口按登记工作区 ID 读取集中存储，目录移走后仍可使用。

**验证结果**　实施前全量 511 项通过，追踪阶段最终全量 **517 项通过**。新增 6 项集成用例，验证同一工作区跨会话、跨工作区、旧追踪、未提交轮次、损坏数据、用量和原工作区入口。末次追踪与架构定向验证 18 项通过，独立规格和代码质量复核通过。

**验收范围**　使用系统临时目录和模拟模型。真实离线 CLI 子进程验证工作区移走后仍可回查。会话示例、编译和差异检查通过。

[会话命令](../mechanisms/conversation_sessions.md) · [追踪查询](../mechanisms/terminal_trace.md) · [实施计划](../superpowers/plans/2026-12-05-session-trace-lookup.md) · [集成测试](../../tests/integration/test_session_trace.py)
