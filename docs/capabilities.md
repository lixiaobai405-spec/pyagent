# 能力与实际代码入口

当前入口、数据流和学习示例见 [架构](architecture.md)、[学习路线](learning-guide.md)、[示例索引](../examples/README.md)。

| 能力 | 实际源码 | 行为与边界 |
| --- | --- | --- |
| Agent loop | `core/loop.py` | 模型 -> 工具 -> 结果；按真实工具调用继续，保证结果配对 |
| 会话与命令 | `core/session.py`、`commands.py`、`session_cli.py` | 串行处理请求和事件，显式保存的会话支持续接和原文回看 |
| [会话追踪回查](mechanisms/terminal_trace.md) | `mechanisms/trace/conversation.py`、`session_cli.py` | 按会话归属和聊天编号查看本地执行步骤及用量 |
| 模型调用与恢复 | `llm/` | SDK 适配、显式认证、429/529 重试和降级；辅助调用不计入主会话 token |
| 文件和命令 | `tools/files.py`、`tools/shell.py` | 读写编辑/glob，Windows 使用 pwsh，进程超时和清理 |
| 代码库地图 | `tools/repo_map.py` | 只读列出目录内的 Python 路径、定义和行号，支持输出上限 |
| [项目概览](mechanisms/project_overview.md) | `commands.py`、`mechanisms/project_overview.py`、`mechanisms/project_git.py`、`core/prompts.py` | `/project` 本地采集当前工具目录，刷新时比较采集结果，后续模型请求使用当前会话的最新概览 |
| 权限与 hooks | `mechanisms/permissions.py`、`hooks.py` | 同一主会话的用户轮与事件轮共享审批模式，文件工具检查工作区路径 |
| Todo | `mechanisms/todos.py` | 当前会话的轻量清单，退出后不恢复 |
| 任务图 | `mechanisms/tasks/` | 持久任务、依赖、认领、完成、文件锁 |
| [工作区 Skill 管理](mechanisms/skills.md) | `mechanisms/skills.py`、`mechanisms/skill_preferences.py` | 项目、全局和内置来源，按工作区启停，刷新提示各 Agent 重读，按需加载正文与引用 |
| 记忆 | `mechanisms/memory/` | 索引、相关性检索、持久提取过滤和合并；可关闭 |
| 上下文压缩 | `mechanisms/context/` | 默认完整回传工具结果和历史；用户可用 `/compact` 手动归档并摘要 |
| 子 Agent | `mechanisms/subagents.py` | 独立 messages，返回摘要；复用模型接口与权限执行器 |
| 后台任务 | `mechanisms/background.py` | 显式 run_in_background，任务目录在派发时固定，通知只消费一次 |
| Cron 调度 | `mechanisms/scheduler/` | 五字段 cron、持久一次性交付、确认和恢复；交互进程运行时调度 |
| 团队协作 | `mechanisms/teams/` | 独立队友消息、idle 认领、计划审批、关机协议和错误释放 |
| Git worktree | `mechanisms/worktrees.py` | 任务绑定 checkout；移除仅为宿主服务方法，未暴露给模型 |
| MCP | `mechanisms/mcp/` | 按工作区保存常用的内置服务，手动连接并注册允许调用的查询工具 |
| Workflow | `mechanisms/workflow/` | 可信注册脚本、并行/流水线、schema 子集、预算、journal/快照恢复 |
| Goal | `mechanisms/goals/` | 依据对话证据判断完成；继续/等待/失败/上限均有明确出口 |

## 保留的持久文件格式

任务 JSON 和记忆文件保留已有数据格式，CLI 使用工作区的集中目录。会话续接提交点及聊天原文见 [普通会话](mechanisms/conversation_sessions.md)。队友邮箱、定时任务和工作流继续使用各自现有格式。

## Workflow 与 Goal

Workflow 处理一批可信步骤怎样执行和恢复，Goal 判断整个用户目标是否有完成证据。Workflow 作为普通工具返回结果，Goal 在同一主循环停止点读取证据。

当前 Workflow 是同步工具调用、内部异步编排。`async_launched` 是课程生命周期名称，不能据此认为宿主已异步返回。默认 `review-changes` 从 `args.changes` 读取变更文本；步骤模型没有直接文件或 Shell 工具。

队友和 Goal 随当前会话管理。权限边界及进程内定时调度见所链接的验收记录。具体测试和限制见 [验收记录](verification.md)。
