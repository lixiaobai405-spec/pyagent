# 能力与实际代码入口

当前入口、数据流和学习示例见 [架构](architecture.md)、[学习路线](learning-guide.md)、[示例索引](../examples/README.md)。

| 能力 | 实际源码 | 行为与边界 |
| --- | --- | --- |
| Agent loop | `core/loop.py` | 模型 -> 工具 -> 结果；按真实工具调用继续，保证结果配对 |
| 会话与命令 | `core/session.py`、`commands.py` | 一份历史、事件串行进入同一循环；退出清理 |
| 模型调用与恢复 | `llm/` | SDK 适配、显式认证、429/529 重试和降级；辅助调用不计入主会话 token |
| 文件和命令 | `tools/files.py`、`tools/shell.py` | 读写编辑/glob，Windows 使用 pwsh，进程超时和清理 |
| 权限与 hooks | `mechanisms/permissions.py`、`hooks.py` | 命令前台逐条确认，后台拒绝交互审批，文件路径边界；非 OS 沙箱 |
| Todo | `mechanisms/todos.py` | 当前会话的轻量清单，退出后不恢复 |
| 任务图 | `mechanisms/tasks/` | `.tasks` 持久任务、依赖、认领、完成、文件锁 |
| 技能 | `mechanisms/skills.py` | 内置/工作区目录、同名覆盖、按需读取正文 |
| 记忆 | `mechanisms/memory/` | 索引、相关性检索、持久提取过滤和合并；可关闭 |
| 上下文压缩 | `mechanisms/context/` | 保存大结果、预算裁剪、摘要、超长恢复；保留工具配对 |
| 子 Agent | `mechanisms/subagents.py` | 独立 messages，返回摘要；复用模型接口与权限执行器 |
| 后台任务 | `mechanisms/background.py` | 显式 run_in_background，任务目录在派发时固定，通知只消费一次 |
| Cron 调度 | `mechanisms/scheduler/` | 五字段 cron、持久一次性交付、确认和恢复；交互进程运行时调度 |
| 团队协作 | `mechanisms/teams/` | 独立队友消息、idle 认领、计划审批、关机协议和错误释放 |
| Git worktree | `mechanisms/worktrees.py` | 任务绑定 checkout；移除仅为宿主服务方法，未暴露给模型 |
| MCP 示例 | `mechanisms/mcp/` | docs/deploy 进程内模拟服务；命名、动态注册和宿主权限 |
| Workflow | `mechanisms/workflow/` | 可信注册脚本、并行/流水线、schema 子集、预算、journal/快照恢复 |
| Goal | `mechanisms/goals/` | 依据对话证据判断完成；继续/等待/失败/上限均有明确出口 |

## 保留的持久文件格式

`.tasks/task_*.json`、`.memory/*.md` 与索引、`.mailboxes/*.jsonl`、`.scheduled_tasks.json`、工作流 runId/快照/journal 字段和稳定缓存键继续沿用初版。无需数据库迁移。新增会话对象只替代原模块全局状态，不增加聊天完整恢复功能。

## Workflow 与 Goal

Workflow 处理一批可信步骤怎样执行和恢复，Goal 判断整个用户目标是否有完成证据。Workflow 作为普通工具返回结果，Goal 在同一主循环停止点读取证据。

当前 Workflow 是同步工具调用、内部异步编排。`async_launched` 是课程生命周期名称，不能据此认为宿主已异步返回。默认 `review-changes` 从 `args.changes` 读取变更文本；步骤模型没有直接文件或 Shell 工具。

真实 MCP transport、OS 沙箱、聊天/队友/Goal 整体恢复、系统级常驻调度不在当前实现范围。具体测试和限制见 [验收记录](verification.md)。
