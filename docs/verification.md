# 0.2.0 机制拆分验收记录

## 终端消息附件（2026-12-08）

- 附件、三种协议、模型切换、会话与终端主回归 **262 项通过，1 项跳过**。跳过项验证 POSIX（可移植操作系统接口）命名管道，仅适用于支持 `mkfifo` 的系统。第二组覆盖请求诊断、用量、追踪、记忆、普通会话及 Skill，**193 项通过**。未排除旧失败的试跑另复现 2 项，涉及 Agent Home 与项目 `.pyagent` 重合时的启动校验，以及队友 Shell 审批提示的大小写断言，均已记于 [0033](progress/0033-global-skill-directories.md)。
- 四个模型使用模拟 SDK，核对 GPT-6.2 Sol、GPT-6.1 Terra、MiMo Flash、DeepSeek Flash 的请求内容与顺序，以及图片能力检查、工具后续、快照续接、读取失败与恢复、压缩和跨会话带入。开启 `--trace-payloads` 时已核对诊断只显示附件标签。摘要、记忆和目标评估的辅助请求也已检查。
- `examples.message_attachments` 在独立临时工作区通过。用两张合成剪贴板图片、一张本地 JPG、日志选行和 pypdf 实际解析的 PDF 选页走普通终端，删除原图和原 PDF 后按 MiMo 续接，再切换 Sol 验证仅带入问答。
- Windows Terminal **1.25.3131.0** 与 Textual **8.2.8** 的原生 Windows 驱动测试通过。从控制台输入队列送入两个终端按键序列，核对 `Ctrl+Alt+V`、四图拒绝和可选 `Ctrl+V` 分流。原先用查表名称模拟按键，漏掉了 Textual 将修饰键规范化为 `alt+ctrl+v` 的情况。新用例先复现失败，应用绑定修正后通过。
- 普通终端实走 `/attach --clipboard`，从本机剪贴板经原生 Win32 图片读取转为 PNG，并在模拟客户端收到的请求中验证格式。剪贴板序列号保持不变，验收输出只记录结果。另有 [手动离线用例](mechanisms/message_attachments.md#离线验收) 可验收实际键盘经 Windows Terminal 转发。
- 键位修正后的定向回归 **33 项通过，2 项跳过**，跳过的是手动键位用例和 POSIX 命名管道用例。
- 补验缺失快照与终端提示时，复现并修复了缺失确认处按 `Ctrl+C` 退出整个会话，以及 Textual 在 `/help` 的记录下误显示待发送附件的问题。空剪贴板提示、同一轮工具往返跳过缺失件、其他附件继续发送和恢复快照后正常续用均通过。该轮定向回归 **64 项通过、2 项跳过**，Windows Terminal 原生驱动场景另行复验 **1 项通过**。
- 当前版本复跑实施计划任务 6 列出的定向组合，**162 项通过、2 项跳过**。跳过项是本机手动键位用例与 POSIX 命名管道用例。独立用量、终端追踪和请求诊断组合 **44 项通过**。
- `uv lock --check`、源码编译、离线示例与 Git 差异检查通过。

[用法](mechanisms/message_attachments.md) · [实施计划](superpowers/plans/2026-12-07-message-attachments.md) · [开发进度](progress/0035-message-attachments.md)

### DeepSeek Flash 真实 API 验收（2026-12-08）

用户明确授权后，用临时工作区、新建会话及现有 `deepseek-flash` 直连配置发起请求。使用 Chat Completions，审批设为 `no-prompt`，验收会话移除工具并关闭记忆、网页能力和自动重试。会话 ID 为 `062f0f764a1e4fb09a606e3e68cd2a68`。追踪仅保存请求证据，未开启 `--trace-payloads`。

| 场景 | 结果 | 请求 | 输入／缓存／输出 token | 费用 |
| --- | --- | ---: | ---: | --- |
| 合成 PNG 加 PDF 第 2 页 | 准确返回图中测试码 `IMG-A5496A` 和第 2 页测试码 `PAGE-038C2A`，回复未出现第 1 页标记 | 1 | 793／0／239 | 账本未知 |
| 实体快捷键粘贴截图并续接 | 用户在 Windows Terminal 中成功发送 `clipboard.png`（325,304 字节）。DeepSeek Flash 返回界面描述，截图、问答和用量写回原会话 | 1 | 1,782／128／779 | 账本未知 |
| **合计** | **两次均完成** | **2** | **2,575／128／1,018** | **2 次未知** |

两次 SDK 请求分别耗时约 2.18 秒与 5.87 秒，输出 token 包含 226 和 376 个推理 token。截图轮以 `--sessions open` 自动沿用原模型。请求追踪记录两条用户消息和一条历史助手消息，校验了同一会话内的原始图片、PDF 文本和新截图快照。用户本轮询问截图界面，上一轮测试码已由首条合成请求验证。验收费以实际账单为准。

## 模型清单扩充与按服务商选择（2026-12-06）

- 项目虚拟环境全量离线回归 **804 项通过，100.39 秒**，模型清单、启动、切换和续接的定向组合 **95 项通过**。源码编译、`examples.model_switching` 和差异检查通过。
- 临时清单覆盖共享连接与完整旧条目混用、脱敏诊断、凭据延迟读取及历史会话匹配。模拟终端覆盖跨组选择、无效编号、取消、清单重排、预览后变更和会话带入。
- 本机清单完成迁移，登记四个 OpenAI 模型与一个 MiMo 模型，移出 Luna。候选和正式清单均经只读解析验证，备份和替换前文件哈希一致。

### OpenAI 专属代理线上验收（2026-12-06）

经用户授权，在系统临时工作区中使用现有命名模型配置、项目的 Responses 适配器、专属代理和用量账本。每个模型先发一条短问答。首次出现代理连接错误的两个模型各补验一次。一次工具验证仅开放 `read_file`，使用一个合成文件，通过项目工具执行器读取并将结果送回模型。验收过程关闭 SDK 自动重试。

| 验收项 | 模型 ID | 结果 | 请求 / 完成 | 已报告输入 token | 已报告输出 token |
| --- | --- | --- | ---: | ---: | ---: |
| 短问答 | `gpt-6.2-sol` | 首次通过 | 1 / 1 | 20 | 5 |
| 短问答 | `gpt-6.2-astra` | 首次与补验均为 `OpenAIProxyError` | 2 / 0 | 未报告 | 未报告 |
| 短问答 | `gpt-6.1-terra` | 首次通过 | 1 / 1 | 20 | 5 |
| 短问答 | `gpt-6.1-sol` | 首次代理连接失败，补验通过 | 2 / 1 | 20 | 5 |
| `read_file` 往返 | `gpt-6.2-sol` | 发起一次工具调用并准确复述文件内容 | 2 / 2 | 184 | 31 |
| **合计** | | **5 次完成，3 次代理连接错误** | **8 / 5** | **244** | **46** |

- `read_file` 两次请求分别报告输入／输出 **73／19** 和 **111／12** token。五次完成请求均报告缓存命中和推理 token 为 0。账本记录了全部 8 次尝试，费用估算均为未知。实际扣费尚未对账。
- Astra 两次均未收到可用于判定项目访问权限的 OpenAI HTTP 响应。之后按用户确认从本机清单移出 Astra 和 GPT-6.1 Sol，结束 Astra 的本机验收。精简后离线检查通过，菜单显示 GPT-6.2 Sol、GPT-6.1 Terra 和 MiMo。

### 精简后终端往返与续接（2026-12-06）

- 先用项目读接口确认本机清单只有三个条目，再在独立临时工作区和用户数据目录登记同样的公开条目，使用合成凭据和模拟客户端运行实际 CLI。两次打开 `/model` 都显示 OpenAI 组的 `1 openai-sol-62`、`2 openai-terra-61` 和 MiMo 组的 `3 mimo-flash`。
- 从默认 MiMo 会话输入模型编号 `1`，选第 2 轮问答并预览确认。GPT-6.2 Sol 的模拟请求收到完整的第 2 轮问答。接着输入模型编号 `3`，选 `1-2` 带回两条问答，核对了其来源会话和原轮次。两次切换都在同一终端创建了独立会话。
- 退出后用 `--sessions continue` 自动续接最新的 MiMo 会话，再用 `--sessions open <会话ID>` 重开 GPT-6.2 Sol 会话。两次都由保存的会话自动选中模型，保留带入问答，并将新一轮写回原会话。六次模型响应均为模拟。另有 29 项模型切换、会话续接和交接定向回归通过。

### 真实 API 终端往返与续接（2026-12-06）

在系统临时工作区和独立用户数据目录运行实际 CLI。只读复用本机清单与现有凭据引用，GPT-6.2 Sol 使用专属代理，MiMo 使用直连。验收请求使用合成问答、简短的测试提示和 384 输出 token 上限，关闭工具和自动重试。

- 从 `mimo-flash` 执行短问答，打开 `/model` 选 `1`，预览并带入该轮。GPT-6.2 Sol 准确复述了带入问答中的测试码。再次打开 `/model` 选 `3`，预览并带入 Sol 刚完成的问答。两次菜单均只列出 GPT-6.2 Sol、GPT-6.1 Terra 和 MiMo，每次切换都在同一终端创建新会话。
- 退出后不传 `--model`，用 `--sessions continue` 自动选中刚保存的 MiMo 会话。核对了保存的来源会话、轮次和发往 MiMo 的完整 Sol 问答。MiMo 首次响应完成，但未原样复述测试码。
- 在另一个临时工作区用合成问答建立保存会话，仅补发一次 MiMo 请求。自动续接后，MiMo 原样复述五位测试码，回复写回原会话。另用 `--sessions open <会话ID>` 重开这组补测中保存的 Sol 会话，自动选中 GPT-6.2 Sol，打开后直接退出，未产生模型请求。

| 阶段 | 模型 | 请求 | 输入 token | 输出 token | 结果 |
| --- | --- | ---: | ---: | ---: | --- |
| 原始问答 | `mimo-v2.6-flash` | 1 | 50 | 18 | 完成 |
| 切换后读取带入问答 | `gpt-6.2-sol` | 1 | 72 | 14 | 准确复述测试码 |
| 退出后自动续接 | `mimo-v2.6-flash` | 1 | 79 | 146 | 自动选中 MiMo，发出了完整的带入问答，回复未原样复述测试码 |
| 补测自动续接 | `mimo-v2.6-flash` | 1 | 77 | 33 | 准确复述合成测试码 |
| **合计** | | **4** | **278** | **211** | **API 响应全部完成** |

四次缓存命中 token 均为 0。MiMo 三次已知费用合计估算 **¥0.000600 CNY**，OpenAI 一次费用未知。实际扣费尚未对账。

### 同一临时工作区带入两条问答并续接（2026-12-06）

- 在同一个临时工作区和用户数据目录完成整个真实 API 流程。从 `mimo-flash` 发起原始问答，输入 `/model` 并选 `1` 切到 GPT-6.2 Sol，带入原始问答。Sol 经专属代理原样复述合成测试码 `646256`。
- 再输入 `/model` 并选 `3` 切回 MiMo，选 `1-2`。预览显示两条带入问答，保存时核对了原始 MiMo 和 Sol 各自的来源会话、轮次与问答正文。
- 退出后运行 `--sessions continue`，自动回到刚保存的 MiMo 会话。核对实际请求依次包含两条原始问答，MiMo 原样回复 `646256`，新问答写回同一个会话。全程共 3 次真实请求，均一次通过。

| 阶段 | 模型 | 请求 | 输入 token | 输出 token |
| --- | --- | ---: | ---: | ---: |
| 原始问答 | `mimo-v2.6-flash` | 1 | 60 | 30 |
| 切换后复述 | `gpt-6.2-sol` | 1 | 91 | 6 |
| 带入两条问答后续接 | `mimo-v2.6-flash` | 1 | 134 | 40 |
| **本轮合计** | | **3** | **285** | **76** |

三次请求缓存命中均为 0。MiMo 两次费用账本估算合计 **¥0.000334 CNY**，OpenAI 一次费用未知。实际扣费尚未对账。

[模型清单扩充与按服务商选择交付记录](progress/0021-grouped-model-catalog.md)

## 会话上下文管理（2026-12-06）

- 项目虚拟环境全量离线回归 **785 项通过，103.28 秒**。阶段验收为存储 54 项、命令与架构 52 项、重建 57 项及 87 项扩展回归。源码编译、CLI 帮助及差异检查通过。
- 覆盖本地命令的模型调用边界、已保存说明与排除的续接、临时说明、旧数据兼容，以及存储出现异常或租约退出时的行为。
- 重建验证了两套问答编号、原问答与追踪的来源、不带入旧工具执行、取消与失败、启动线程失败、预览后的状态变化，以及新会话在第一次新回复前的打开和续接。目标事件启动后保持暂停，成功发布及旧会话关闭后才开始处理。
- `examples.conversation_context` 使用真实终端命令路由和模拟客户端。自动化与示例的数据目录均位于系统临时目录，本机正式数据路径解析为 `D:\.pyagent`。

[会话上下文管理交付记录](progress/0020-conversation-context-management.md)

## 工作区记忆管理（2026-12-05）

- 基线 **649 项通过**。全部阶段实施及独立复核后，项目 `.venv` 的最终全量回归 **749 项通过，109.80 秒**。测试的工作区、用户数据、pytest 缓存及示例均使用系统临时目录。
- 存储覆盖稳定 ID、同名及全字段去重、旧记录的显式补写、跨进程锁、版本竞争、索引错误与事务中断。CLI 覆盖离线只读、编辑预览、确认、取消、冲突草稿及启停删除。
- 模拟主模型和辅助模型验证状态与会话排除同时作用于目录、候选及正文。自动更正验证用户本轮证据、粘贴日志过滤、版本检查和两类来源统一处理。针对删除补充了后续无关输入保持删除、明确重新提供后创建新 ID 的回归。
- 自动合并覆盖单条精炼、来源重叠与变更、停止信号、事务回滚和新 ID 的召回。`examples.memory`、离线 CLI 冒烟、帮助、`compileall` 和差异检查通过。本机正式路径解析为 `D:\.pyagent`。本轮使用模拟模型验收。

[工作区记忆管理交付记录](progress/0019-workspace-memory-management.md)

## OpenAI 专属代理与终端模型切换（2026-12-05）

- 最终在项目虚拟环境运行 `pytest -q`，**649 项通过，78.18 秒**。
- 开发前全量 561 项通过。阶段一先做 118 项离线组合验证，再进入阶段二。`start.ps1` 和 `start.cmd` 使用临时配置选择 `openai-luna` 并退出，期间没有提交模型请求。
- 模拟 SDK 调用验证命名模型的凭据和请求头隔离、代理传输参数，以及代理连接故障的终止与脱敏。模拟终端验证先预览再切换、按原模型续接、改名匹配及用量归属。
- 复核后补充会话原子发布中断、原会话资源关闭异常和失败通知保留测试。会话交接回归也覆盖同一工作区定时任务在同一分钟去重。定向验证、`examples.model_switching`、源码编译及补丁检查通过。
- 2026-12-06 用户通过 `pyagent --model openai-luna` 手工验收项目内的真实 OpenAI 文本问答。截图显示该轮两次模型请求均完成，工具执行为零，用量有记录，费用未知。真实工具闭环和实际额度变化仍待线上验收。

## 会话追踪回查与工作区 Skill 管理（2026-12-05）

两项能力按顺序实施并复核。会话追踪阶段全量 **517 项通过**。工作区 Skill 管理及在途请求快照修复完成后，最终全量 **561 项通过，73.73 秒**。

- 追踪验证了聊天编号、工具步骤及用量、未提交轮次、跨会话和跨工作区的拒绝、旧数据和损坏行兼容、目录移走后的真实离线 CLI，以及原工作区追踪入口。
- Skill 验证了各来源优先级、临时工作区间偏好隔离、原子并发更新、集中数据边界、重开会话和刷新。主 Agent、临时子 Agent 和队友均通过模拟工具读取验证。队友测试包含真实临时 Git 工作树，以及在途请求尚未完成时刷新和停用技能。
- 两个离线示例、`compileall`、`git diff --check` 和项目 `.pyagent/skills/` 的忽略规则均通过。测试和示例使用系统临时目录与模拟模型，验证后 `D:\.pyagent` 为空。

[会话追踪交付](progress/0016-session-trace-lookup.md) · [工作区 Skill 交付](progress/0017-workspace-skills.md)

## 项目概览命令（2026-12-05）

实施前全量 472 项通过。补齐会话接入的依赖边界后，在项目虚拟环境用 `pytest -q -p no:cacheprovider` 执行最终全量，**511 项通过，耗时 73.78 秒**。`compileall` 和 `git diff --check` 通过，新增文档相对链接已核对。

- Git 与代码库地图定向回归 27 项通过，验证两个状态位、未跟踪路径、子目录隔离、内容筛选器和暂存状态保留。
- 概览与代码库地图定向回归 38 项通过，验证多模块资料、四段输出、`HEAD` 更新、状态比较范围、输出上限及路径边界。
- 架构与会话接入最终定向回归 85 项通过，其中 `/project` 集成测试 7 项。验证局部及全部失败、目录移走、真实关联工作树切换、压缩和续接。
- 31 个离线示例通过。独立执行 `examples.project_overview` 验证刷新差异、两次扫描共零次模型调用、普通请求收到新版背景。测试夹具和示例数据使用系统临时目录和模拟模型。验证后 `D:\.pyagent` 根目录仍为空。

[项目概览交付记录](progress/0015-project-overview.md)

## 工作区数据、普通会话续接与 MCP（2026-12-04）

项目虚拟环境最终全量测试 **472 项通过**。阶段定向验收为集中存储 78 项、会话续接 120 项、MCP 77 项及后续 60 项补充回归。末次网关地址指纹修正另通过 19 项定向测试。阶段用例与全量测试有重叠。

- 在系统临时目录验证工作区登记、跨进程文件锁、工具产物隔离、在线和离线查询使用同一集中路径。源码检出的本机配置解析到 `D:\.pyagent`。
- 会话覆盖全局与按工作区查看、两种改名、跨工作区打开、按最新完整轮次续接及原文回看。验证压缩、进程中断、保存失败、模型过滤和网关路由变化。网关配置不匹配在构造模型客户端前报告。
- MCP 覆盖保存选择与实时连接隔离、部分失败后继续、已有目录冲突、断线刷新、取消及注册回滚。离线本地子进程示例覆盖读取已保存的清单并显式连接。
- 从实际 PowerShell 启动入口验证离线查询。`compileall` 和 `git diff --check` 通过。真实模型和远端 MCP 的验收沿用现有专项记录。

## 最新：Tavily 搜索后端与跨币种服务账本（2026-11-03）

完整测试 **342 passed in 42.81s**，较此前308项新增34项。compileall、git diff --check通过；examples.tavily、examples.web、examples.usage离线通过，未新增依赖、未修改锁文件和启动脚本。

- 后端选择：WEB_SEARCH_PROVIDER默认mimo，支持tavily；主Agent默认Anthropic不变，web_fetch共用；没有自动重试或跨后端降级。
- Tavily正式工具循环验证：主Agent提出web_search，独立服务请求只收到查询，来源进入tool_result；主模型两条记录加一条服务记录共享轮次；不转发主历史、主模型或MiMo密钥。
- HTTP层离线验证固定api.tavily.com/search、Bearer认证、JSON请求与独立连接关闭；401/302/429/500、无效JSON、非对象响应和超大响应不重试，错误不泄露正文或凭据。
- 请求参数显式include_usage=true，关闭answer/raw/auto，basic默认且可选advanced。来源去重、非法URL过滤、结果和摘要长度限制。
- schema3服务记录保存报告credits、服务商请求ID、USD价格快照；缺失/负数/bool/非数值计量标未知，不按深度推算；无费率时美元费用未知，有费率才估算。CNY与USD不相加，服务请求不混入token或token缺失计数，schema1/2保持兼容。
- 写账失败和warnings-as-errors不覆盖成功服务结果。配置无效值拒绝、Tavily密钥repr隐藏、MiMo模型参数不阻断Tavily路径均有验证。
- requesting-code-review独立只读审查：相关搜索组合60项、既有用量组合20项通过，未发现需阻断的正常路径缺陷。

本次未读取或改写真实.env，未调用Tavily/MiMo真实API，未产生真实费用或消耗真实credits，未Git提交。Tavily真实连接与控制台credits对账需用户填写本地独立密钥后验收。美元估算并非实际扣款。

## MiMo 搜索工具与本地网页读取（2026-11-03）

最终完整测试 **308 passed in 15.58s**，较此前251项新增57项；`compileall -q src examples` 与 `git diff --check` 通过。`examples.web`、`examples.usage`、`examples.responses_protocol` 均离线通过；start.cmd --help显示新增--web，start.ps1 --workspace test-1 --usage all --details保持20次/73445token/¥0.03710524的历史结果。

- 正式AgentSession使用Anthropic假SDK提出web_search调用，工具内部独立Chat Completions请求，来源通过tool_result回传；主历史不泄露到搜索请求，三次模型调用同属一个轮次且用途/协议分开记录。
- 已安装OpenAI SDK使用MockTransport验证/v1/chat/completions、thinking禁用、force_search、关键词限制与插件计量，无真实HTTP请求。
- 模型费用、插件调用与页面数、插件人民币价格快照分别保存；缺失计量不冒充零，未知模型价格仍保留已知插件费用；旧schema1账本兼容。
- 网页地址、端口、DNS私网/链路本地/组播/转换地址、重定向检查，固定IP和TLS主机名分别验证；响应类型、字节/字符截断、缓慢响应头及connection.sock=None的超时中断有回归测试。
- requesting-code-review独立只读审查复跑50项并发现响应头总时限边界，已用watchdog与显式超时标记修复，添加两项中断测试；插件价与模型价解耦建议已落实。
- ENABLE_WEB/--web默认关闭，SDK客户端延迟创建与关闭、外部主模型密钥禁止复用、独立搜索凭据优先均已验证。无新增依赖，启动脚本和锁文件未改。

本次未读取/改写真实.env、未发起真实搜索或网页网络请求、未产生API/插件费用，未Git提交。真实插件调用与控制台对账尚待用户按web文档验收。独立搜索服务后端与MCP server不在本次范围。

## Responses 与终端用量账本（2026-11-02）

完整测试：**251 passed in 23.62s**；相较此前218项，新增33项。`compileall -q src examples`、`git diff --check`、两个新增离线示例通过。启动脚本 `start.cmd --help`、`start.cmd --usage all --details` 和 `start.ps1 --usage today` 退出0；start.cmd / start.ps1 的SHA256与前次记录一致，未增加依赖或更改锁文件。

- Responses：真实会话配合模拟SDK验证工具往返、call_id配对、reasoning加密项目回放、截断工具JSON不执行、拒绝/过滤可见、失败和非完成状态报错。默认仍为Anthropic，openai旧值保持Chat Completions含义。
- 真实已安装SDK使用内存MockTransport验证Anthropic与Responses的HTTP路径、请求序列化和usage解码；不发送网络请求。当前锁定SDK使用httpx2，测试直接复用该依赖。
- 计费：缓存不重复累加、推理明细不重复加价、Flash例子¥0.00616、未知计量/模型/端点不误报零费用、缓存创建未定义语义标未知、历史价格快照持久化。
- 记录：失败调用和参数兼容重试逐次入账、辅助调用绑定用途、线程上下文隔离、三个独立进程并发追加60条无遗漏。写账失败以及warnings-as-errors不会覆盖模型返回。
- 终端：自动轮次摘要、/usage查询和--usage无配置查询；查询分支不会加载.env或创建客户端，普通查询不覆盖最近模型轮次。
- requesting-code-review独立只读审查复验24项测试并发现warning异常传播边界；已修复并加入全套回归。

本次未读取或改写真实.env，未调用真实API，未产生模型费用，未Git提交。MiMo真实兼容字段和实际账单对账仍未验收。外部直接注入model=/evaluator=而绕过正式适配器的请求不在账本覆盖范围。以下保留历史记录。

## 响应与重试边界修复（2026-11-02）

本次仅修改 `llm/translate.py` 与 `llm/recovery.py` 两个生产代码文件，新增 19 项回归用例。完整测试结果：**218 passed in 23.16s**；`compileall -q src examples` 和 `git diff --check` 通过（Git 仅提示按现有配置将 LF 转为 CRLF）。

- refusal 保留为内部文本；普通正文与拒绝说明可共存；空 content_filter 响应给出明确提示。保留原 end_turn/allow 语义，目标完成仍由 Goal 判断。
- 明确 HTTP 状态码不再被正文数字覆盖；无状态码的长上下文错误直接上抛。其余兜底只认异常类型、明确 HTTP/status 提示或限流/过载措辞。
- 重试耗尽保持 RuntimeError 接口，通过异常链保留最后一次错误。
- 会话级离线用例验证拒绝说明确实出现在输出，以及 400 长上下文错误经过摘要后成功继续。
- 在临时工作目录复验 start.cmd --help、start.cmd --demo、start.ps1 --resume，全部退出 0，恢复显示 agents=0 tokens=0；启动脚本未改写。

本次未读取真实密钥、未调用真实 API、未执行 Git 提交。以下保留此前各阶段的历史验收记录，其测试数量不代表最新总数。

日期：2026-11-02。项目：`D:\codex-pj\python_agent\python_agent`。

初版记录另存于 [历史验收](history/2026-11-02-initial-verification.md)。当前源码按 [架构说明](architecture.md) 拆分，学习入口见 [学习路线](learning-guide.md)。

本文主体是 0.2.0 机制拆分验收；文末另附 OpenAI 协议适配验收，其中包含一次真实模型调用。因此前文的“未调用真实模型 API”“未产生真实 API 费用”等表述只适用于机制拆分验收本身。

## 环境与范围

- Windows、PowerShell 7、项目独立 `.venv`、Python 3.13.9。
- `uv.lock` 固定依赖，anthropic 2.3.0；包版本更新为 0.2.0。
- 模型任务使用 FakeModel/FakeClient/MockAgentRunner；真实 SDK 仅测试客户端构造，不发模型请求。
- 真实 Shell 测试只执行临时工作区命令；Git worktree 验证和示例仅使用自行创建的临时仓库与合成提交。
- 本节（0.2.0 机制拆分验收）未读取真实 `.env` 值、未调用真实模型 API、未连接真实 MCP、未提交或推送项目代码；真实调用记录见文末 OpenAI 协议验收。

## 已执行结果

| 检查 | 结果 |
| --- | --- |
| 源码环境 `python -m pytest -q` | **150 passed in 16.29s** |
| `python -m compileall -q src examples` | 通过 |
| 原行为回归迁移 | 初版 49 项测试的对应行为保留，改用公开组件接口 |
| 全部学习示例 | 19 个均通过；子进程禁止外部 socket 连接，仅允许 Windows asyncio 内部 socketpair |
| 源码结构 | 78 个运行 Python 文件（含包入口，不含内置技能参考代码）；最大文件 211 行 |
| 中文机制材料 | 18 篇机制说明、学习路线、架构、示例索引齐全；30 份 Markdown 的本地链接检查通过 |
| `uv build --wheel` | 成功构建 `python_agent-0.2.0-py3-none-any.whl` |
| wheel 内容 | 包含新的机制目录与 4 个内置技能；不含旧 `python_agent/runtime/` |
| 第二隔离环境安装 wheel | 成功；实际导入路径为第二环境 `site-packages`，版本 0.2.0 |
| 项目外临时目录：wheel CLI help/demo/resume | 全部退出 0；demo completed；resume agents=0、tokens=0 |
| 第二环境全部测试 | **150 passed in 16.43s** |
| 原课程仓库 | `git status --short` 空；HEAD 仍为 `ce8f9f186058939da54c9d6fead78dfb5d0fd6c3` |

独立安装验证中，测试与示例文件由本地 checkout 提供，运行包来自 wheel；结构测试检查源码目录，行为测试使用已安装包。不是把测试、docs 或 examples 宣称为 wheel 自带资源。

离线演示首次显示 `status=completed agents=11 tokens=883`，数值来自模拟 runner；恢复显示 `agents=0 tokens=0`。该离线演示未产生真实 API 费用；真实调用与费用见文末 OpenAI 协议验收。

## 一键启动验证

`start.cmd` 与 `start.ps1` 未改写，实际复验：

- 从项目外目录运行 `start.cmd --help`：退出 0。
- `start.cmd --demo --workspace <含中文和空格的临时路径>`：completed，退出 0。
- `start.ps1 --resume --workspace <同一路径>`：缓存命中，退出 0。
- 显式指定不存在的配置文件，清除模型环境变量后启动：退出 2，保留配置提示；未发送模型请求。
- 将 PowerShell 脚本复制到缺少 `.venv` 的临时目录：退出 2，给出 README 环境指引。

本次未改写启动脚本；验收时的 SHA256：

```text
start.cmd  B67CE7E969E19E7EA015F98E4F2EE9AE390F51A6B25FBBF3C194C5ADF9BF4652
start.ps1  8FDB636E4DFA6575F38B4D49290683CA77AAE2B7D32C592B84D7B42F1AEBDE12
```

## 交叉审查与回归修复

独立审查分别核对机制拆分与代码质量，并与旧逻辑比较。最终定向复核 18 项通过，无剩余重要发现。

此次补充回归覆盖：

- 模拟 MCP 只读路由不能被模型额外参数改成写入路由；固定路由使用工厂闭包。
- 非截断工具轮恢复默认 max_tokens 预算。
- 历史压缩不导致本轮最终回答丢失。
- 停止前不确认尚未处理的持久一次性调度；失败时恢复交付。
- 调度指令保留在当前会话的有效请求中，跨回合 `/compact` 仍是权威输入。
- 持续截断和其他终止出口释放已完成任务的工作目录租约。
- 主/子 Agent 停止后不执行同响应后续工具；取消结果仍与 tool_use_id 配对，最后一轮返回 stopped。
- 审批后、Stop hook 后及 Goal 后检查停止，避免停止后开始新工具或辅助模型调用。

## 保留与未验证边界

任务、记忆、邮箱、定时和工作流的文件格式及稳定缓存键不变，无数据库迁移。旧源码与测试备份在本机 `.venv/refactor-baseline/`，已迁出的旧构建目录和缓存也归档在该处；不参与运行或发布。

本节未验证真实模型鉴权/模型权限/第三方协议兼容性和费用（OpenAI 协议的真实端点验证见文末）；MCP 仍仅模拟。未在 Linux/macOS 运行，未做断电恢复或生产负载验收。文件路径/权限层不是操作系统沙箱，普通聊天、队友和 Goal 不提供完整会话恢复；已开始的同步网络调用仍依赖 SDK 超时退出。

## OpenAI 协议适配验收记录

日期：2026-11-02。设计与计划见 [OpenAI 协议适配设计](superpowers/specs/2026-11-02-openai-protocol-design.md) 与 [实现计划](superpowers/plans/2026-11-02-openai-protocol.md)。

范围：新增 OpenAI Chat Completions 适配（`llm/openai.py`）、纯函数翻译层（`llm/translate.py`）、静态协议注册表（`llm/providers.py`）；`MODEL_PROTOCOL` 选择协议，默认 `anthropic`；新增中立变量 `LLM_MODEL` / `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_AUTH_TOKEN` 与 `LLM_KEEP_REASONING`，旧名继续可用。

| 检查 | 结果 |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q` | **199 passed**（含新增翻译层、适配器、注册表、配置、错误分类测试；终审修复后复跑） |
| `.\.venv\Scripts\python.exe -m compileall -q src` | 通过 |
| `.\.venv\Scripts\python.exe -m python_agent --demo` | `OFFLINE DEMO: status=completed`，退出 0 |
| 默认协议未配置真实凭据 | 退出 2，提示替换示例密钥，未发请求 |
| `tests/core/test_architecture.py` | 通过（无动态导入、无模块级可变全局） |

测试隔离说明：本文验收机器的宿主进程向子进程注入了含 `[::1]` 的 `NO_PROXY`，`httpx2` 会把它解析成非法代理挂载并在构造 SDK 客户端时抛 `InvalidURL`。`tests/conftest.py` 增加 autouse fixture，在测试进程内剔除带方括号的条目，使 3 个「真实 SDK 构造」测试可稳定通过。该处理只作用于测试进程，生产运行时仍完全按宿主环境行为，不是产品层规避。

真实联调（OpenAI 协议，DeepSeek 端点）：

```powershell
$env:MODEL_PROTOCOL="openai"; $env:LLM_BASE_URL="https://api.deepseek.com"; $env:LLM_MODEL="deepseek-flash"
.\.venv\Scripts\python.exe -m python_agent --no-memory --max-turns 6 "读取 README.md 的前 10 行，然后用一句话告诉我这个项目是什么"
```

结果：退出码 0，发生一次 `read_file` 工具调用，输出正确概述。DeepSeek 在带 `tools` 的请求中缺少历史 `reasoning_content` 会返回 400，本次「工具调用 → 结果 → 最终回答」多轮链路成功，说明思考内容回传生效。该次调用产生真实 token 费用，未记录具体金额。

未验证：Anthropic 协议的真实端点调用（实现未改动，由既有测试覆盖）、OpenAI 官方端点、流式输出、图片/文档内容块，以及 `max_completion_tokens` 之外的服务端参数差异。
