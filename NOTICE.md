# 来源与整合说明

本项目基于本地 `learn-claude-code`，上游版权为 shareAI Lab，使用 MIT License。完整许可证见 [LICENSE](LICENSE)。

整合时本地上游 Git HEAD：`ce8f9f1`，提交标题 `fix: keep s11 and s15 process cleanup working on Windows (#586)`。本项目未联网刷新上游代码。

| 新项目文件 | 主要来源 |
| --- | --- |
| `core/`、`tools/` 与多数 `mechanisms/` | `s15_integrated_harness/code.py` 的对应机制与集成流程，改为实例状态与显式依赖 |
| `mechanisms/memory/` | `s09_memory/code.py` 的记忆存储、检索和提取部分 |
| `mechanisms/workflow/` | `s16_workflow_runtime/code.py` 的工作流运行时和工具适配部分 |
| `mechanisms/goals/` | `s17_goal_loop/code.py` 的 Goal 状态、判断器和控制器 |
| `builtin_skills/` | 原仓库 `skills/` 四个技能及支持文件 |

`s15` 已覆盖当前 s01-s14 的集成能力；旧版 `agents/` 下的逐课实现和 `s_full.py` 不再额外复制，避免两套类似工具与循环。教学网站、场景可视化、章节图片和重复教程不属于运行依赖。

主要适配：显式客户端注入、独立服务对象与普通包导入、统一 CLI、统一 Workspace、Windows 文件锁、PowerShell 7 执行、Goal 停止判断、轮数限制、后台证据投递、退出清理、内置技能打包、离线测试。0.2.0 将原集成文件按机制拆分，取消随机模块名/`sys.modules` 注入。模拟 MCP 保留教学性质，不作为真实服务接入交付。

本项目代码运行时不读取相邻课程文件；后续上游更新需要独立比较后合并，不能自动覆盖适配内容。
