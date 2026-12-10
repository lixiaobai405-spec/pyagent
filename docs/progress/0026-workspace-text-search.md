# 0026 工作区只读文本搜索

2026-12-06 上线 `search_text` 内置工具。Git 仓库通过 `git ls-files` 枚举候选，Python 在工具工作目录内完成有界的字面搜索，返回相对路径、行号和文本片段。

64 项定向测试与离线示例通过。Petclinic 实测在 4 个文件命中 14 处，逐条核对行号，审批事件为 0。`rg` 优化及单轮记忆复用留待后续。[Petclinic 验收结果](../petclinic-dev/2026-12-06-pyagent-harness-improvement-plan.md#第二阶段验收结果)
