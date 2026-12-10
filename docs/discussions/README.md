# 项目讨论归档

## 何时保存

- 默认保存值得后续回查的项目问答。满足任一条件即可归档：查清了项目的实际行为或限制，收集了可复用的排查线索，形成了具体的改进建议，或讨论了开发方向和取舍。
- 通用概念解释和一次性的命令查询通常直接回答。用户说「记下来」时保存指定主题，用户说「这条不记」时跳过该条。
- 摘要和依据使用可以放入仓库的内容。涉及密钥、令牌、真实配置值或个人资料时，仅记录脱敏后的事实。

## 分类和状态

| 类别 | 判断依据 | 常用状态 |
| --- | --- | --- |
| 功能现状 | 项目已有功能的行为、用法或限制 | 待核实、已核实 |
| 问题与排查 | 异常现象、复现线索、根因或排查结论 | 待核实、已核实、已解决 |
| 功能改进 | 可以独立讨论和验收的功能建议 | 待讨论、已确认、暂缓 |
| 架构与开发方向 | 跨模块取舍、演进优先级或长期开发约定 | 待讨论、已确认、暂缓 |

每个主题选一个主类别。项目现状和排查结论以源码、文档、测试或实际输出为依据，缺少证据时标为「待核实」。建议默认标为「待讨论」，用户明确采纳后标为「已确认」。已确认表示接受方案，功能交付状态见 [项目开发进度](../progress/README.md)。

## 记录流程

1. 回答项目问题并判断是否归档。先查下方索引，同一主题有新结论、证据或状态时更新原记录及对应索引行。
2. 新主题在本目录创建 `YYYY-MM-DD-topic.md`，日期取首次归档当天，主题名用简短英文。记录标题、类别、状态、更新日期和结论。有相关依据或待办时一并补上。新记录在索引加一行。
3. 在本轮回复末尾附上实际保存的记录链接。写入失败时说明归档尚未完成。

## 讨论索引

| 主题 | 类别 | 状态 | 更新日期 |
| --- | --- | --- | --- |
| [终端消息的文件和截图输入](2026-12-07-message-input-attachments.md) | 功能现状 | 已核实 | 2026-12-08 |
| [项目对话自动归档](2026-12-04-project-discussion-archiving.md) | 架构与开发方向 | 已确认 | 2026-12-04 |
| [第三轮人工验收与独立模型配置](2026-12-04-online-acceptance.md) | 功能现状 | 已核实 | 2026-12-04 |
| [新一轮开发后项目状态](2026-12-04-project-status.md) | 功能现状 | 已核实 | 2026-12-06 |
| [终端追踪的文件粒度与保存位置](2026-12-04-terminal-trace-storage.md) | 功能现状 | 已核实 | 2026-12-04 |
| [Python Agent 的能力缺口与下一步](2026-12-04-agent-roadmap.md) | 架构与开发方向 | 待讨论 | 2026-12-06 |
| [会话追踪回查与工作区 Skill 管理](2026-12-04-session-trace-workspace-skills.md) | 架构与开发方向 | 已确认 | 2026-12-05 |
| [项目概览命令](2026-12-05-project-overview-command.md) | 功能改进 | 已确认 | 2026-12-05 |
| [工作区记忆管理](2026-12-05-workspace-memory-management.md) | 功能改进 | 已确认 | 2026-12-05 |
| [会话上下文管理](2026-12-05-conversation-context-management.md) | 功能改进 | 已确认 | 2026-12-05 |
| [OpenAI 接入与终端模型切换](2026-12-05-openai-model-switching.md) | 架构与开发方向 | 已确认 | 2026-12-06 |
| [模型清单扩充与按服务商选择](2026-12-06-grouped-model-catalog.md) | 功能改进 | 已确认 | 2026-12-06 |
| [Spring Petclinic 实战与 pyagent 协作方式](../petclinic-dev/2026-12-06-petclinic-pyagent-practice.md) | 架构与开发方向 | 已确认 | 2026-12-06 |
| [Petclinic 后续开发方向与 MiMo 实测安排](../petclinic-dev/2026-12-07-petclinic-mimo-development-backlog.md) | 架构与开发方向 | 候选任务历史，后续已切换 Sol | 2026-12-07 |
| [从 Petclinic 到兽医院的递进任务设计](../petclinic-dev/2026-12-07-veterinary-hospital-task-sequence.md) · [兽医院主线关卡执行表](../petclinic-dev/2026-12-07-veterinary-hospital-execution-plan.md) | 架构与开发方向 | 九关和实验配置已确认 | 2026-12-07 |
| [兽医专长筛选 Sol 重跑](../petclinic-dev/2026-12-07-vet-specialty-filter-sol-run.md) | 问题与排查 | 第一关通过，已复现完成通知后的审批重试 | 2026-12-07 |
| [可预约时段 Sol 实测](../petclinic-dev/2026-12-07-appointment-slots-sol-run.md) | 架构与开发方向 | 第二关通过，后台通知、工具时序及独立验收已核实 | 2026-12-07 |
| [创建预约 Sol 实测](../petclinic-dev/2026-12-07-create-appointment-sol-run.md) | 架构与开发方向 | 第三关通过，已记录问题发现者和独立复验 | 2026-12-07 |
| [预约改期与取消 Sol 实测](../petclinic-dev/2026-12-07-reschedule-cancel-sol-run.md) | 架构与开发方向 | 第四关通过，已核实改期、占位、取消和旧表迁移 | 2026-12-07 |
| [签到与候诊 Sol 实测](../petclinic-dev/2026-12-07-check-in-waiting-queue-sol-run.md) | 架构与开发方向 | 第五关通过，已记录问题发现者、追加提示和独立验收 | 2026-12-07 |
| [接诊与病历 Sol 实测](../petclinic-dev/2026-12-07-consultation-record-sol-run.md) | 架构与开发方向 | 第六关通过，病历锁定和国际化回归均已复核 | 2026-12-07 |
| [账单与模拟结算 Sol 实测](../petclinic-dev/2026-12-07-billing-settlement-sol-run.md) | 架构与开发方向 | 第七关通过，金额快照、模拟结算和后台通知已复核 | 2026-12-07 |
| [院内账号与权限 Sol 实测](../petclinic-dev/2026-12-07-clinic-role-access-sol-run.md) | 架构与开发方向 | 第八关通过，真实会话、角色及归属均已复核 | 2026-12-07 |
| [门诊综合验收 Sol 实测](../petclinic-dev/2026-12-07-clinic-workflow-acceptance-sol-run.md) | 架构与开发方向 | 第九关通过，九关主线完成，容器跳过原因已归档 | 2026-12-07 |
| [Petclinic 九关实测复盘与 pyagent 优化顺序](2026-12-07-nine-gate-pyagent-retrospective.md) | 架构与开发方向 | 复盘已核实，后续改动用 DeepSeek Flash 复测 | 2026-12-07 |
| [Petclinic 九关 DeepSeek Flash 完整回归](../petclinic-dev/2026-12-08-nine-gate-deepseek-replay.md) | 问题与排查 | 原项目九关通过，逐关工具、归因和优化对照已存档 | 2026-12-08 |
| [Petclinic 兽医院服务工作台现状](../petclinic-dev/2026-12-08-veterinary-workbench-status.md) | 功能现状 | 已核实 | 2026-12-08 |
| [Petclinic 兽医院服务平台设计](../petclinic-dev/2026-12-08-veterinary-platform-design.md) | 架构与开发方向 | 待讨论 | 2026-12-08 |
| [Petclinic 多院区平台一次性开发提示词](../petclinic-dev/2026-12-08-veterinary-platform-one-run-prompt.md) | 架构与开发方向 | 待试跑 | 2026-12-08 |
| [pyagent 轮次时间与输入缓存](../petclinic-dev/2026-12-08-pyagent-turn-time-cache.md) | 问题与排查 | 修复与离线对照通过，服务端用量待验证 | 2026-12-08 |
| [Petclinic 三终端预览启动修复](../petclinic-dev/2026-12-08-petclinic-preview-startup-fix.md) | 问题与排查 | 已解决 | 2026-12-08 |
| [pyagent 执行与验收优化](2026-12-07-harness-execution-verification-plan.md) · [DeepSeek Flash 实测](../petclinic-dev/2026-12-07-pyagent-deepseek-execution-results.md) | 功能改进 | 已验证退出码、项目回执、后台通知及按需归档 | 2026-12-07 |
| [pyagent 后续缺陷与优化优先级](2026-12-07-harness-followup-priorities.md) · [实施清单](2026-12-07-harness-followup-implementation.md) · [真实模型复测](../petclinic-dev/2026-12-08-harness-followup-results.md) | 架构与开发方向 | 六项优化已交付与复测 | 2026-12-08 |
| [后台完成通知与 Shell 审批重试](2026-12-07-notification-shell-approval-loop.md) | 问题与排查 | 已修复，离线回归与 Sol 后台接续通过 | 2026-12-07 |
| [pyagent 终端显示精简](../petclinic-dev/2026-12-06-terminal-display.md) | 功能改进 | 已确认 | 2026-12-06 |
| [pyagent 终端回复排版](../petclinic-dev/2026-12-06-terminal-reply-formatting.md) | 功能改进 | 已确认 | 2026-12-06 |
| [终端追踪的整轮耗时](../petclinic-dev/2026-12-06-terminal-trace-duration.md) | 功能改进 | 已确认 | 2026-12-06 |
| [MiMo 主模型请求等待与中断](../petclinic-dev/2026-12-06-mimo-request-interrupted.md) | 问题与排查 | 已核实 | 2026-12-06 |
| [Petclinic 主人搜索实测排查](../petclinic-dev/2026-12-06-owner-search-agent-diagnosis.md) | 问题与排查 | 已核实 | 2026-12-06 |
| [Petclinic 全名顺序字符检索提示词](../petclinic-dev/2026-12-07-owner-ordered-name-search-prompt.md) | 功能改进 | 已确认 | 2026-12-07 |
| [Petclinic 开发停在调查阶段的框架排查](../petclinic-dev/2026-12-07-pyagent-harness-stall-analysis.md) · [15 次回读对照](../petclinic-dev/2026-12-07-petclinic-artifact-read-replay.md) | 问题与排查 | 四项已修复，已定位回读裁剪与持续调查行为 | 2026-12-07 |
| [关闭自动裁剪后的 Petclinic 实测](../petclinic-dev/2026-12-07-petclinic-full-context-sol.md) | 问题与排查 | 已核实工具原文进入每次后续请求，Sol 完成编辑并执行测试 | 2026-12-07 |
| [Shell 与四个文件工具的输入和返回](2026-12-07-shell-and-file-tool-contracts.md) | 功能现状 | 已核实工具输入、返回和工作区外写入边界 | 2026-12-08 |
| [后台 Shell 免审批与 Sol 兽医分页实测](../petclinic-dev/2026-12-07-vet-pagination-background-sol.md) | 功能改进 | 已确认，后台 Maven 派发、测试和模型接收通知均已核实 | 2026-12-07 |
| [pyagent 运行框架改进方案](../petclinic-dev/2026-12-06-pyagent-harness-improvement-plan.md) | 功能改进 | 已确认 | 2026-12-06 |
| [pyagent 审批模式切换](../petclinic-dev/2026-12-06-terminal-approval-modes.md) | 功能改进 | 已确认 | 2026-12-06 |
| [按厂商组织模型清单与 DeepSeek 接入](../petclinic-dev/2026-12-06-model-directory-deepseek.md) | 功能改进 | 已确认 | 2026-12-07 |
| [pyagent 终端命令输出折叠](../petclinic-dev/2026-12-06-terminal-output-collapse.md) | 功能改进 | 已确认 | 2026-12-06 |
| [Tavily 与网页搜索的两个后端](2026-12-04-tavily-search-backends.md) | 功能现状 | 已核实 | 2026-12-04 |
| [Pi 与当前 pyagent 的机制对比](2026-12-07-pi-pyagent-comparison.md) | 架构与开发方向 | 待讨论 | 2026-12-07 |
| [按职责分层与代码可读性](2026-12-07-readable-code-layering.md) | 架构与开发方向 | 已确认 | 2026-12-07 |
| [选择开发讨论技能](2026-12-07-development-discussion-skills.md) | 架构与开发方向 | 已核实 | 2026-12-07 |
| [将仓库技能添加到 pyagent 全局目录](2026-12-08-import-global-skills.md) | 功能现状 | 已核实 | 2026-12-08 |
| [pyagent 内置技能的保留与调整](2026-12-08-builtin-skill-scope.md) | 架构与开发方向 | Q2–Q6 已实施，完整会话回归待复验 | 2026-12-08 |
