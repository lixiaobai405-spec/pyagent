# pyagent 内置技能的保留与调整

- 类别：架构与开发方向
- 状态：Q2–Q6 已实施，完整会话回归待复验
- 更新日期：2026-12-08

用户确认内置技能只放随 `pyagent` 分发、使用当前工具可验收的常用流程，优先覆盖日常开发和 `pyagent` 自身能力。个人偏好或依赖特定工具链的流程可放入全局技能目录。用户已确认表中 `code-review`、`agent-builder`、`mcp-builder` 和 `pdf` 的调整方向。`pdf` 在可用的可选替代版本就绪后迁移。

| 条目 | 调整 | 依据 |
| --- | --- | --- |
| `code-review` | 保留并聚焦单 Agent 的差异审查，按严重度给出文件行号、影响和测试缺口。 | 内置版提供通用检查清单。已安装的同名全局版要求固定 Git 比较基准，并行检查项目规范和原始需求。同名时全局版默认优先，内置版可显式选择。[内置技能](../../src/python_agent/builtin_skills/code-review/SKILL.md) · [全局技能源文件](../../.agents/skills/engineering/code-review/SKILL.md) |
| `agent-builder` | 保留最小 Python Agent 入门，使用可加载的文本引用存放关键示例。 | 原正文指向 `.py` 引用和生成脚本。技能入口仅读取 `references/` 下支持的文本格式。[运行示例](../../src/python_agent/builtin_skills/agent-builder/references/minimal-agent.md) · [加载入口](../../src/python_agent/mechanisms/skills.py#L207) |
| `mcp-builder` | 围绕 `docs_local` 的连接、调用和结果核对提供上手流程。 | 原注册步骤写入 Claude 配置，仓库已有 `/mcp` 命令及本地文档服务。[新技能](../../src/python_agent/builtin_skills/mcp-builder/SKILL.md) · [本地文档服务](../mechanisms/mcp.md#连接本地文档服务) |
| `pdf` | 验证可选版本后迁出内置集合，按需复制安装。 | PDF 处理路线依赖单独安装的本地工具。[可选技能](../../optional_skills/pdf/SKILL.md) |
| 变更验收 | 作为新增首选。先读项目的检查配置，已配置时走命名检查并报告回执，无配置时运行项目文档声明的测试或构建。 | 当前已有 `verification_status`、`verify_project`、后台完成通知和执行回执可供复用。[项目验收机制](../mechanisms/verification.md) |

## Q6 · 变更验收技能

随包提供 `builtin:verify-change`。首版以 `SKILL.md` 说明如何选择现有检查、等待进程完成及报告验收证据，供用户要求验收改动、执行检查或核实交付结果时使用。

1. 从用户验收条件、变更涉及的文件和项目文档确定验收范围。项目注册了验收工具时，用 `verification_status` 读取检查名称和状态。用 `verify_project` 跑项目声明的必跑检查，再补与变更有关的可选检查。同一轮首次调用命名检查会启用已有必跑门禁。
2. 还未声明项目验收配置时，沿用项目文档或任务配置里的测试、静态检查或构建命令，调用 `bash` 的单程序模式记录实际退出码。缺少可信命令或运行条件时，标记相应范围未验证。磁盘上已有命名配置但会话还没有对应工具时，说明需要重新加载会话，以保持命名回执的要求。
3. 等待后台完成通知。提交结论前核对 `verification_status`。当 `inputs` 已声明且发生变化时，使用新回执覆盖 `stale` 状态。输出检查名称或命令、实际结果和证据。区分通过、失败、跳过、未运行和已过期覆盖范围。

底层验收机制已交付。设计阶段复跑 `tests/integration/test_execution_receipts.py`，20 项全部通过，覆盖退出码、后台通知、缺跑阻断、旧回执失效及报告跳过。[现有验收机制](../mechanisms/verification.md) · [开发进度](../progress/0032-harness-followup.md)

## 实施清单

- [x] 更新三个已有内置技能，添加最小 Agent 的可加载运行示例。
- [x] 新增 `verify-change`，复用配置检查和普通回执两条路径。
- [x] 验证 PDF 可选版本并迁出内置目录，记录安装路径。
- [x] 独立验证技能目录、示例、两条验收路径和发行包。
- [ ] 当前工作区的附件模块可导入后，复跑依赖完整会话的组合回归。

[交付和验证结果](../progress/0034-builtin-skills.md) · [PDF 可选技能](../../optional_skills/pdf/SKILL.md)
