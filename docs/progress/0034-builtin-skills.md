# 0034 · 内置 Skill 调整与 PDF 可选迁移

**完成范围**　保留并重写 `code-review`、`agent-builder` 和 `mcp-builder`，新增 `verify-change`。代码审查聚焦指定差异和证据，最小 Agent 示例存为可读取的 Markdown 引用，MCP 入门走本地 `docs_local`。变更验收复用命名检查和普通 Shell 回执。PDF 移至 `optional_skills/pdf`，可复制到项目或全局技能目录。

**验证结果**　技能目录定向回归 44 项通过，包含配套引用、可选 PDF 安装与刷新。独立调用实际的 `/skills list` 与 `/skills reload` 路由通过。最小 Agent 示例使用模拟模型读取一次本地文件，返回 `Build ready`。本地 MCP 的真实 stdio 服务列出并命中 `setup.md` 第 2 行。两条验收路径分别通过命名检查和单进程退出码验证。PDF 验证了本地转换、提取、合并及拆分。离线构建的 wheel 含四个内置技能和最小 Agent 示例。

**待复验**　组合回归在收集测试时受当前工作区附件改动影响，`attachments.py` 引用了尚缺的 `python_agent.mechanisms.pdf_text`。技能目录回归单独运行并通过，待附件模块可导入后复跑完整会话测试。各技能的真实模型触发未逐个执行。

**复跑更新**　附件解析模块补齐后，补充组合中 193 项通过。另有两项复现了 [0033](0033-global-skill-directories.md) 已记录的失败，分别为 Agent Home 路径冲突与队友 Shell 审批文案断言。详见 [附件离线验收](../verification.md#终端消息附件2026-12-08)。

[技能用法](../mechanisms/skills.md) · [讨论记录](../discussions/2026-12-08-builtin-skill-scope.md) · [机制测试](../../tests/mechanisms/test_workspace_skills.py)
