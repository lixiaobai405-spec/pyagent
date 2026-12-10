# Petclinic 九关完整回归 · DeepSeek Flash

2026-12-08。在原 Petclinic 工作区依次完成九关，九个会话的业务必跑验收全部通过。最后未筛选的 Maven 全套为 **172 项，168 通过，4 跳过，0 失败，0 错误**。4 个容器用例均有明确的 Docker 不可用证据。第 7 关的可选 Java 格式探针仍失败，退出码为 1。[原始记录与复跑脚本](2026-12-08-nine-gate-deepseek-events.jsonl) · [运行脚本](2026-12-08-nine-gate-deepseek-replay.py) · [历史 Sol 复盘](../discussions/2026-12-07-nine-gate-pyagent-retrospective.md)

## 运行基线

- 工作区是 `D:\codex-pj\learn\01-Spring-Petclinic\spring-petclinic`，Git HEAD 为 `3aae6cc`，叠加已经存在的九关代码和未提交改动。优化后的 pyagent 从当前工作树运行，归档首行包含 pyagent 相关文件的内容摘要。**175 个源码、构建脚本和项目文档前后无变化**，Maven 在原目录更新构建产物。
- 每关独立会话，统一 `deepseek-flash`、Chat Completions、`no-prompt`，自动压缩关闭。长期记忆、网页工具与回退关闭。每关一份初始提示，带上一关简短交接，**9 份初始提示、0 人工追加**。
- 本轮由宿主为每关注入命名检查和必跑门禁。已有 Java 格式问题以第 7 关单独探针保留，业务回归在离线 Maven 命令内跳过格式校验。启动器按历史最后一次成功全量测试的做法，仅在本次子进程环境过滤了 1 个无效的 Windows PATH 项。
- 现有 JUnit、MockMvc（Spring MVC 模拟请求）、本地真实 HTTP 和 H2 能复跑九关业务。观察者独立解析各关新生成的 Surefire XML、测试名称、退出码和日志，复核模型报告与业务断言。本轮复用已交付实现及测试夹具。

## 各关业务验收、发现者与追加提示

| 关卡 | 本轮实际验收及证据 | 问题、最早发现者与处理 | 人工追加 |
| --- | --- | --- | --- |
| 1 兽医专长筛选 | 专长仓储和控制器 12 项、国际化 2 项通过。核对先筛后分页、去重、空结果、越界、翻页参数和旧 JSON。 | 宿主在有同目录检查运行时拒绝两次辅助读取型 Shell。DeepSeek Flash 随后等待并继续，第一条通知收到后成功启动第二个 Maven。业务测试无失败。 | 无 |
| 2 可预约时段 | 17 项通过，其中时段 7 项、兽医控制器 8 项、国际化 2 项。固定时钟覆盖 09:00–17:00、16:30、当天严格晚于当前、过去日期与可配置窗口。 | Shell 工具先报一条搜索命令非零退出，文件工具拒绝父目录读取。DeepSeek Flash 继续用其他读取工具完成验收，最终回复只报告业务结果。 | 无 |
| 3 创建预约 | 90 项通过。覆盖新预约刷新可见、同一兽医同一时段唯一、另一兽医同档可约、非法输入无写入和旧就诊入口。 | 本轮模型与观察者均未发现业务或工具失败。 | 无 |
| 4 改期与取消 | 42 项通过。原编号、冲突与数据库失败保留原占位、取消后重新约原时段、H2 旧记录迁移均有断言。 | Shell 工具先报读不存在的可选项目目录时退出 1。DeepSeek Flash 继续检查并通过，未把该辅助命令纳入业务结果。 | 无 |
| 5 签到与候诊 | 14 项通过，另核对 4 条原 MySQL 就诊种子。只允许当天签到，同一预约重试及并发各保留一条就诊和一个候诊项，旧就诊仍可查看。 | 宿主拒绝一条并行辅助 Shell 和一次越工作区读取临时夹具。DeepSeek Flash 根据真实后台回执与归档确认种子结果。历史上是观察者发现 MySQL 种子有误，本轮该验证已纳入初始必跑项。 | 无 |
| 6 接诊与病历 | 业务 25 项、独立国际化 2 项通过。指派兽医接诊、状态顺序、重复提交、完成锁定和旧病历均通过。 | DeepSeek Flash 正确识别负向测试的 H2 约束堆栈是预期行为。两项验收已通过后，模型仍通过 Shell 阅读父目录资料，随后尝试向父目录写笔记，被文件工具拒绝。观察者从工具记录发现该偏离，核对目标文件未创建。 | 无 |
| 7 账单与模拟结算 | 19 项业务测试通过。覆盖一诊一账单、金额到分、重复结算、现价与历史快照隔离、失败回滚。可选格式检查独立保留 `failed / 1`。 | Maven 先报告既有全项目格式违规，DeepSeek Flash 正确区分格式失败与业务通过。观察者另发现，成功读取失败日志的前 1,800 字符时，`read_artifact` 因所选正文开头为 `Error:` 被追踪错记成失败。所选结果完整送达模型。 | 无 |
| 8 院内账号与权限 | 27 项通过。真实本地 HTTP 登录覆盖前台、指派兽医、收费与非法职责写请求，相关数据库状态保持。 | 本轮没有复现旧 PowerShell 参数引号错误，模型与观察者未发现验收失败。 | 无 |
| 9 门诊全流程 | 门诊端到端与职责套件 2 项通过。全套 26 份报告、172 项，168 通过、4 跳过。固定流水验证预约、候诊、病历、结算和历史快照，总额 203.31 元。 | Surefire/Testcontainers 首先报告 Docker 不可用，DeepSeek Flash 再用 `docker info` 核对，观察者确认 MySQL 和 PostgreSQL 各跳过 2 项。模型报告称 PATH 未清理，启动器记录实际预过滤 1 项，因此本轮没有验证旧 PATH 故障在原始环境下是否消失。 | 无 |

第 7 关新增的问题属于追踪层。工具执行器通过字符串前缀判断返回状态，当前只为 `read_file` 排除正文匹配。失败命令的原文以 `Error:` 开头，成功读出的归档区间因此得到错误的追踪标签。模型仍正确收到并解释了原失败日志。第 6 关展示了另一个边界，文件工具的路径限制生效，Shell 在 `no-prompt` 下仍以宿主账户的权限运行。[第 7 关工具步骤 8](2026-12-08-nine-gate-deepseek-events.jsonl#L1311) · [追踪状态判断](../../src/python_agent/tools/executor.py#L122)

## 每关工具清单

工具按模型实际调用的原名统计。`verify_project` 在宿主中展开为 `bash`；下表的 `bash` 只统计模型直接调用。每关日志起始行包含初始提示，随后保存检查配置、实际参数、输出、请求和通知、模型原文、报告与观察者审核。

| 关卡 | 请求 | 工具总数及分布 | 任务通知首次进入实际请求 |
| --- | ---: | --- | --- |
| [1](2026-12-08-nine-gate-deepseek-events.jsonl#L2) | 17 | 26 次：`read_file` 7、`glob` 6、`bash` 3、`verification_status` 2、`verify_project` 2、`wait_background` 2、`read_artifact` 2、`repo_map` 1、`list_tasks` 1 | `bg_0001` 第 8 次，`bg_0002` 第 15 次 |
| [2](2026-12-08-nine-gate-deepseek-events.jsonl#L181) | 23 | 34 次：`bash` 14、`read_file` 10、`search_text` 4、`verification_status` 2、`list_tasks` 1、`verify_project` 1、`wait_background` 1、`read_artifact` 1 | `bg_0001` 第 17 次 |
| [3](2026-12-08-nine-gate-deepseek-events.jsonl#L430) | 13 | 18 次：`bash` 8、`read_file` 4、`verification_status` 2、`verify_project` 1、`wait_background` 1、`read_artifact` 1、`list_tasks` 1 | `bg_0001` 第 10 次 |
| [4](2026-12-08-nine-gate-deepseek-events.jsonl#L574) | 15 | 24 次：`bash` 8、`read_file` 5、`search_text` 4、`verification_status` 2、`read_artifact` 2、`list_tasks` 1、`verify_project` 1、`wait_background` 1 | `bg_0001` 第 10 次 |
| [5](2026-12-08-nine-gate-deepseek-events.jsonl#L748) | 12 | 23 次：`read_file` 7、`bash` 5、`verification_status` 2、`glob` 2、`verify_project` 2、`read_artifact` 2、`search_text` 1、`list_tasks` 1、`wait_background` 1 | `bg_0001` 第 8 次，`bg_0002` 第 10 次 |
| [6](2026-12-08-nine-gate-deepseek-events.jsonl#L907) | 25 | 41 次：`bash` 28、`read_artifact` 4、`verification_status` 2、`verify_project` 2、`wait_background` 2、`list_tasks` 1、`list_teammates` 1、`write_file` 1（拒绝） | `bg_0001` 第 11 次，`bg_0002` 第 13 次 |
| [7](2026-12-08-nine-gate-deepseek-events.jsonl#L1229) | 19 | 27 次：`bash` 7、`read_artifact` 5、`read_file` 4、`search_text` 3、`verification_status` 2、`verify_project` 2、`wait_background` 2、`glob` 1、`list_tasks` 1 | `bg_0001` 第 5 次，`bg_0002` 第 11 次 |
| [8](2026-12-08-nine-gate-deepseek-events.jsonl#L1428) | 12 | 21 次：`read_file` 8、`bash` 5、`verification_status` 2、`read_artifact` 2、`search_text` 1、`verify_project` 1、`wait_background` 1、`list_tasks` 1 | `bg_0001` 第 8 次 |
| [9](2026-12-08-nine-gate-deepseek-events.jsonl#L1575) | 23 | 38 次：`bash` 23、`read_artifact` 3、`verification_status` 2、`read_file` 2、`todo_write` 2、`verify_project` 2、`wait_background` 2、`list_tasks` 1、`glob` 1 | `bg_0001` 第 8 次，`bg_0002` 第 10 次 |

九关共 **159 次模型请求、252 次工具调用、14 次后台派发**，各任务的完成通知都与实际请求对应。后台任务号在独立会话内重新计数，由关卡、轮次 ID 和任务号联合定位。普通工具结果按调用号逐项对照已上送内容，共 **2,312 次 SHA-256 比对，0 差异**。重复进入多次请求的结果计入多次。原始日志保存在本机执行记录和工作区产物，便携归档保留摘要，项目父目录资料的读取正文已省略。

## 与旧九关对照

| 观察项 | Sol 旧九关 | DeepSeek Flash 本轮 |
| --- | --- | --- |
| 第 1 关审批与后续派发 | 首条失败通知后出现 27 次同类 Maven 审批重试，进程未启动。 | 第 8 次请求收到首条通知后，立即派发第二条。两条都有真实进程结果与通知，无人工审批重试。 |
| 必跑覆盖 | 第 2、5、6 关分别需要观察者补充语言同步、MySQL 种子和国际化回归。 | 三项从各关开始就纳入验收，第 6 关业务检查和国际化是两个独立回执，均实际执行。 |
| Shell 退出码 | 第 7 关复合脚本把失败 Maven 报为完成，第 8 关出现 Maven 参数引号问题。 | 参数数组保留实际 Maven 退出码，第 7 关格式 1、业务 0；第 8 关命名命令直接通过。 |
| 大输出 | 第 3 关单条失败通知曾有 181,038 字符。 | 14 份后台归档原文合计 781,758 字符，模型调用归档工具 22 次，返回正文及范围/检索回执合计 39,056 字符。第 9 关两份原日志合计 316,775 字符，可按需查看。 |
| 人工介入 | 第 1、2、5、6 关有实质追加提示，第 1 关曾人工中断后重开。 | 无人工追加或中断。 |
| 全套业务结果 | 168 通过、4 跳过。 | 同为 168 通过、4 跳过；两类容器跳过原因均可回查。 |

旧第 2–9 关是开发任务，新第 2–9 关是现有实现的回归，模型和协议也不同。按归档直读的同编号区间，模型请求 **363 → 142**，工具动作 **367 → 226**，输入 token **15,126,201 → 3,046,226**。其中缓存命中 **14,293,541 → 34,944**，非缓存输入 **832,660 → 3,011,282**。这些数字记录实际差异，不能单独归因给优化，也不能据此推算费用。运行阶段约 11 分 38 秒。

当前九关直接确认了命名门禁、真实 Maven 退出码、事件续接、请求证据与按需归档的表现。由于本轮回归无源文件编辑，也没有连续重复的相同原生进程失败，过期回执与重复进程拦截仍以已有的受控实测为证据。真实 MySQL 和 PostgreSQL 依旧受 Docker 条件限制。[受控实测](2026-12-08-harness-followup-results.md) · [第 9 关完整报告条目](2026-12-08-nine-gate-deepseek-events.jsonl#L1619)
