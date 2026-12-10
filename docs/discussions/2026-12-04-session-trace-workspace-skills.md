# 会话追踪回查与工作区 Skill 管理

- **类别**　架构与开发方向
- **状态**　已确认
- **更新日期**　2026-12-05

## 用户已选定的方向

- 从普通会话快速找到指定轮次的执行记录。
- 提供项目级与全局两种用户管理的 Skill 来源，让 Agent 在相应工作区查看可用技能。术语见[项目词汇表](../../GLOSSARY.md)。

## 第一轮提案

### 会话追踪回查

1. 保留聊天历史的原文和轮次 ID，并给已保存轮次增加按时间排列的会话内编号。建议 `pyagent --sessions trace <会话ID>` 列出轮次，追加编号或轮次 ID 查看摘要，再追加工具步骤号看详情。复用现有工具状态、耗时、退出码和用量展示。查询按会话所属的登记工作区读取集中数据，在项目目录暂时不可用时也可查询。显式工作区与会话归属冲突时报错。有效轮次没有可读文件时提示「无可用追踪」。[会话入口](../../src/python_agent/session_cli.py#L119) · [执行追踪查询](../../src/python_agent/mechanisms/trace/history.py#L30)
2. 建议同时覆盖中断、失败等未保存进聊天历史的普通轮次。新追踪在轮次开始时记下所属普通会话的标识，归属明确且有记录时，会话执行列表可将其标为「未保存到聊天」，按轮次 ID 查看。聊天编号按已保存轮次递增。旧的已保存轮次可按已有轮次 ID 关联。无归属的旧记录依然可走原工作区追踪查询。现有追踪缺失时无法诊断关闭、写入失败或文件后来被移除等具体原因。[轮次与提交边界](../../src/python_agent/core/session.py#L55) · [追踪开始事件](../../src/python_agent/mechanisms/trace/runtime.py#L37)

### 工作区 Skill 管理

3. 项目级 Skill 沿用所选工作区根下的 `skills/<名称>/SKILL.md`。全局 Skill 位于实际生效的用户数据目录 `skills/<名称>/SKILL.md`，本机默认即 `D:\.pyagent\skills`。内置 Skill 仍随程序提供。甲、乙分别作为工作区启动时，均可看到全局技能，各自看到自己目录中的项目级技能。项目归属使用现有工作区解析规则。[技能目录组装](../../src/python_agent/bootstrap.py#L131) · [用户数据目录解析](../../src/python_agent/infrastructure/agent_home.py#L193)
4. 人和 Agent 可识别 Skill 的来源。建议启用项的摘要提供给模型，正文继续按需加载。未指定来源的同名 Skill 按项目级、全局、内置选取。指定 `project:<名称>`、`global:<名称>` 或 `builtin:<名称>` 可以选择对应的启用版本。[技能目录与加载](../../src/python_agent/mechanisms/skills.py#L21)
5. 建议所选工作区内发现的 Skill 默认可用。用户可通过 `/skills list` 查看当前来源、状态和同名默认项，并用 `/skills disable global:pdf`、`/skills enable global:pdf` 改变指定来源的状态。偏好保存在该工作区的用户数据目录中，从下一轮起影响目录展示和加载。停用当前默认项后，列表显示实际生效的下一个启用版本。已加载过的文本可能还在旧会话上下文内。偏好可单独存储，沿用当前工作区存储，现有 MCP 偏好文件有独立格式。[MCP 偏好格式](../../src/python_agent/mechanisms/mcp/preferences.py#L36)

## 第二轮确认与澄清

- 用户确认 Q1、Q4、Q5，分别对应会话内轮次编号与追踪入口、同名技能的来源优先级和显式选择、按工作区启停。Q3 的项目级标准路径采用用户指定的 `<工作区>/.pyagent/skills/<名称>/SKILL.md`，取代第一轮提议。全局技能正文放在生效的用户数据目录的 `skills/` 下。技能启停偏好、会话及追踪使用集中用户数据目录。
- 会话 ID 和工作区 ID 是各自生成的 32 位十六进制 UUID。工作区显示名与会话显示名可独立修改和重名，分别保存在工作区登记与会话元数据中。改名时关联 ID 保持原值。[会话创建与改名](../../src/python_agent/mechanisms/conversations.py#L227) · [工作区登记与改名](../../src/python_agent/infrastructure/agent_home.py#L148)
- Q2 中的追踪是实际发生的执行步骤。追踪开启时，当前已逐步写入工具开始、结果状态、耗时、脱敏后的有限输出等记录。工具失败后仍得到并保存最终回复的轮次会进入聊天历史。Q2 拟覆盖整轮中断、触达上限或因保存失败等原因没有提交到聊天历史的轮次，让会话列表也能找到该轮已有的追踪。异常退出时能展示已写入的事件。内容继续沿用现有记录范围，Q2 待用户确认。[追踪记录范围](../mechanisms/terminal_trace.md#记录范围)
- 建议允许项目技能随 Git 仓库共享。本仓库当前整目录忽略 `.pyagent/`，可为项目技能子目录设置例外。旧的工作区 `skills/` 建议作为兼容来源，优先读取新路径下的同名技能。本仓库没有旧根级 `skills/` 目录，兼容面向其他已有工作区。两项均待用户确认。[当前 Git 忽略规则](../../.gitignore#L23)
- 如果项目 `.pyagent` 与用户数据目录解析到同一路径，项目与全局技能目录也会重合。后续需明确这种配置下的来源判定，确保技能的共享范围符合用户选择。

## 第三轮确认与提案

### 已确认

- Q2：会话执行列表包含归属明确、已写入追踪但未提交到聊天历史的普通轮次，可用轮次 ID 打开。已保存的聊天编号独立递增。
- Q6：项目级 Skill 作为本机项目配置，保留本仓库对整个 `.pyagent/` 的 Git 忽略规则。项目级 Skill 不随仓库发布。
- Q7：保留对旧工作区根 `skills/` 的读取兼容，同名时优先使用 `.pyagent/skills/`。两条路径都归为项目级来源。

### 本轮提案（均已确认）

8. 在保存的会话内增加 `/trace session` 列出本会话的执行轮次，使用 `/trace turn <聊天轮次编号或轮次ID> [步骤号]` 展开。`/trace 02` 沿用现有的步骤查询含义。会话内和离线入口使用同一套会话、轮次和步骤查找规则。[现有交互命令](../../src/python_agent/commands.py#L121) · [追踪查询解析](../../src/python_agent/mechanisms/trace/history.py#L36)
9. 主 Agent、临时子 Agent 和团队队友共享选中工作区的启用技能目录，均可按需加载。任务绑定的 Git 工作树只决定基础工具的工作目录，技能来源仍取启动会话选定的工作区。技能加载使用当前 Agent 已有的工具权限。[工具组装](../../src/python_agent/bootstrap.py#L119) · [队友工具和工作目录](../../src/python_agent/mechanisms/teams/teammate.py#L6)
10. 允许通过已启用 Skill 的读取入口加载同一技能目录 `references/` 内的 Markdown 和纯文本。按技能内的相对路径定位，校验解析后的路径仍在被选中的技能目录范围内。全局技能引用走该入口访问，中央用户数据目录仍受现有项目文件工具边界限制。[现有技能加载](../../src/python_agent/mechanisms/skills.py#L41) · [工作区路径边界](../../src/python_agent/infrastructure/workspace.py#L22)
11. 启动或续接会话时扫描本机 Skill 文件。添加、编辑或移除文件后，可用 `/skills reload` 手动重新扫描，从下一轮起使用新目录。已确认的启停命令从下一轮生效，无需重新扫描。
12. 当实际用户数据目录等于 `<工作区>/.pyagent` 时，共用的 `skills/` 目录只作为全局来源加载一次，并在技能列表说明来源重合。当前工作区仍可通过兼容的根级 `skills/` 提供项目级技能。这样同一个文件具有明确的共享范围。[用户数据目录解析](../../src/python_agent/infrastructure/agent_home.py#L193)

### Q11 的刷新语义

用户确认 Q8–Q12，并询问手动刷新是否用于避免在同一段对话中修改 Skill 后仍使用旧说明。当前 Skill 扫描会读取并缓存正文。拟定的 `/skills reload` 会从磁盘重扫，下一轮的技能目录和后续 `load_skill` 读取使用刷新后的版本。此前已经返回给模型的正文属于聊天上下文，可能继续存在。若已在当前对话中使用的技能发生变化，建议本轮刷新提示列出该技能，并在下一轮提示 Agent 使用前重新加载。[扫描与缓存](../../src/python_agent/mechanisms/skills.py#L21)

## 正式设计

用户确认刷新时列出变更的 Skill，并提醒 Agent 下次使用前重新读取。两项已确认方案各自整理为正式设计：

- [会话追踪回查设计](../superpowers/specs/2026-12-05-session-trace-lookup-design.md)
- [工作区 Skill 管理设计](../superpowers/specs/2026-12-05-workspace-skills-design.md)

两项功能已按会话追踪、工作区 Skill 管理的顺序分阶段实施和验收。追踪阶段全量 517 项通过，最终全量 561 项通过。[会话追踪交付](../progress/0016-session-trace-lookup.md) · [工作区 Skill 交付](../progress/0017-workspace-skills.md)
