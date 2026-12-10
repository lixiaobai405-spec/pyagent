# Spring Petclinic 实战与 pyagent 协作方式

- 类别：架构与开发方向
- 状态：已确认
- 更新日期：2026-12-06
- 实验工作区：`D:\codex-pj\learn\01-Spring-Petclinic\spring-petclinic`
- 记录目录：用户指定本次 Petclinic 实战的工作记录统一放在 `docs/petclinic-dev/`。

## 当前观察

用户已在 Petclinic 工作区打开 pyagent，目标是开发实际项目并检验 pyagent 的能力。首次只读检查时分支为 `main`，`HEAD` 为 `3aae6cc`，有 29 个已跟踪文件存在改动，另有未跟踪的 `笔记1.md`。改动范围涉及 Java 源码、页面模板和样式。现有改动的来源以及对应测试结果待核实。已确认主人查找的 HTTP 入口在 `OwnerController.java`，仓库包含 `OwnerControllerTests.java`。首次检查未运行测试。

## 当前开发预览

用户已按[三终端启动笔记](../../../../learn/01-Spring-Petclinic/notes/2026-12-05-终端启动命令.md#保存后自动刷新页面)启动开发环境。日常页面验收使用 [本机预览](http://127.0.0.1:3000/)。

| 终端 | 当前职责 |
| --- | --- |
| Spring Boot | 在 `127.0.0.1:8081` 提供应用，直接读取源码目录中的 Thymeleaf 模板和静态资源。 |
| SCSS 监听 | 通过 LibSass Maven 插件监听 `src/main/scss/` 并重新生成 CSS。 |
| BrowserSync | 在 `127.0.0.1:3000` 代理到 `8081`，监听 HTML 与静态文件，为浏览器提供刷新或样式更新。 |

HTML、SCSS 和静态 JavaScript 的保存后预览按启动笔记操作。Java 业务代码走单独的编译和重启流程。2026-12-06 只读检查时，`3000` 和 `8081` 的首页均返回 HTTP 200。向 `3000` 发送带 HTML `Accept` 请求头的请求，响应包含 BrowserSync 客户端，客户端脚本端点也返回 HTTP 200。本轮沿用用户启动的进程，未通过编辑文件重测自动刷新。

## 协作分工

- 用户在 `spring-petclinic` 工作区通过 pyagent 开发项目，借此检验 pyagent 的实际表现。Codex 在当前聊天负责记录进度、解答问题，协助开发和使用 pyagent，包括提供可直接粘贴到 pyagent 的提示词。本次实战的开发进展、提示词和排查结论统一归档到 pyagent 仓库的 `docs/petclinic-dev/`，逐轮记录 pyagent 的实际结果和 Codex 介入的环节。
- 后续修改 `D:\codex-pj\python_agent\python_agent` 时，只运行覆盖本次改动的必要测试用例或测试模块，无需运行 pyagent 的全量测试。

## 建议的测试方式

- 默认每轮选一个可以独立验收的小任务。先给出目标、范围和通过条件，让 pyagent 自主找入口和验证方法。遇到阻塞时，先依据追踪给一条提示，再按证据决定是否复核或协助。用户以学习或尽快交付为目标时，可以直接要求讲解或共同实现。
- 首轮建议只读摸底。查看工作区结构和 Git 状态，找出主人搜索从页面到查询的调用链和现有测试，提出一个小需求及验证方案。随后选一个小改动检验编辑、命令执行和测试闭环。
- 当前终端可以先用 `/project` 刷新概览，用 `/trace` 回查一轮，用 `/trace --failed` 查看失败步骤。需要跨天继续时，后续可在 Petclinic 目录启动 `pyagent --sessions new "Petclinic 实战"`，通过 `pyagent --sessions open <会话ID>` 明确续接。已有持久会话可以直接沿用。参见[项目概览](../mechanisms/project_overview.md)、[会话续接](../mechanisms/conversation_sessions.md)和[终端执行追踪](../mechanisms/terminal_trace.md)。

## 记录字段

每轮记录任务与通过条件、开始前的 Git 状态、模型与会话或轮次 ID、实际改动、验证命令与结果、用户或 Codex 的介入次数、待查事项。运行失败时先记录复现条件、第一处失败和证据位置，再判断是 Petclinic 代码、运行环境、模型决策还是 pyagent 工具行为所致。涉及凭据的内容只保留脱敏后的事实。

有实际结果后逐轮补录。终端追踪和 Git 差异用于核对 Agent 的自述，未运行的验证标为待验证。需要比较模型时，先让输入、初始工作区状态和验收标准一致，再比较独立完成情况。

2026-12-07 用户指定后续真实开发测试先使用 MiMo，暂缓 OpenAI。候选开发题、首个可运行提示词、工作过程留档字段和框架优化证据见[Petclinic 后续开发方向与 MiMo 实测安排](2026-12-07-petclinic-mimo-development-backlog.md)。

同日第一关 MiMo 中断后，用户指定改用 Sol，后续 pyagent 真实模型测试统一使用 `no-prompt`。第一关已由 Sol 完成并通过验证。[Sol 重跑与验收记录](2026-12-07-vet-specialty-filter-sol-run.md)

## 实战反馈

- 2026-12-06 用户已使用 `mimo-v2.6-flash` 在 Petclinic 工作区进行了几轮对话，自评回答效果尚可，反馈执行追踪与用量信息占用过多终端空间。[终端显示精简讨论](2026-12-06-terminal-display.md)
- 2026-12-06 用户反馈模型回复中的原始 Markdown 标记影响阅读，希望进一步改善正文排版，并明确 pyagent 仓库后续改动只做必要的定向验证。[终端回复排版讨论](2026-12-06-terminal-reply-formatting.md)
- 2026-12-06 用户在实际 MiMo 对话中确认了回复外框和高亮，随后提出按秒、分、时显示整轮耗时。[整轮耗时显示与验收](2026-12-06-terminal-trace-duration.md)
- 2026-12-06 Petclinic 搜索修改轮次在主模型响应阶段中断。此前的记忆检索已完成，该轮没有执行工具。[MiMo 请求等待与中断](2026-12-06-mimo-request-interrupted.md)
