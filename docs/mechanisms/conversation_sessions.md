# 会话续接与聊天历史

普通运行 `pyagent` 会开启临时交互。通过 `--sessions new` 开始可保存的会话，每次完成普通对话轮次后保存上下文和聊天原文。退出后可以打开同一会话继续，恢复时使用相同的模型服务、模型协议和模型配置。

| PowerShell 命令 | 作用 |
| --- | --- |
| `pyagent --sessions list` | 按工作区分组查看所有已登记的工作区及其会话 |
| `pyagent --sessions list --workspace .` | 只看当前目录对应的工作区 |
| `pyagent --sessions new "需求讨论"` | 新建可续接会话，名称可省略 |
| `pyagent --sessions continue` | 打开当前工作区最近一次成功保存了完整轮次或重建起点的会话 |
| `pyagent --sessions open <会话ID>` | 进入指定会话所属工作区并续接 |
| `pyagent --sessions history <会话ID>` | 查看重建时带入的问答和来源，以及本会话已保存的聊天编号、轮次 ID、用户输入和 Agent 的最终回复 |
| `pyagent --sessions trace <会话ID>` | 列出该会话的执行记录和对应的聊天编号 |
| `pyagent --sessions trace <会话ID> <编号或轮次ID> [步骤]` | 回查对应轮次的工具及用量摘要，或展开一个工具步骤 |
| `pyagent --sessions rename-session <会话ID> "新会话名"` | 修改会话显示名称 |
| `pyagent --sessions rename-workspace <工作区ID> "新工作区名"` | 修改工作区显示名称 |

会话和工作区以列表中的 ID 定位，名称可以重复。显式 `--workspace` 和会话归属冲突时，命令会提示错误。工作区路径缺失时，仍可查看列表、聊天历史和执行记录。另一个终端打开同一段可写会话时会看到占用提示，历史与追踪查询仍可使用。

## 重建、模型切换与续接

在已保存会话中使用 `/context rebuild --keep 1-3`，可在同一工作区用选中的问答和当前模型创建新会话。`/model use <简称>` 通过同一交接流程创建使用所选模型的新会话。新会话初始化成功后才对列表和续接入口可见，首次新回复之前即可按 ID `open` 或用 `continue` 续接。普通会话从首次保存完整轮次起参与 `continue` 排序。补充说明或记忆排除的单独更新会立即保存，`continue` 的排序依据仍是完整轮次或重建起点的保存时间。[上下文管理](context.md) · [模型切换](model_switching.md)

`--sessions history` 先显示重建起点，以「带入 1」起编号，并标出每条问答的原会话 ID 和原聊天编号。新会话产生的问答另从「第 1 轮」编号。再次重建后，「带入」条目仍指向最初的问答。要查看该条问答的执行记录，例如来源显示为 `<原会话ID> 第 3 轮`，使用 `pyagent --sessions trace <原会话ID> 3`。模型切换带入的临时会话问答会标明「临时会话」来源。

会话文件位于用户数据目录的 `workspaces/<工作区ID>/sessions/<会话ID>/`。本机 `.pyagent-path` 指向 `D:\.pyagent`，可用 `--agent-home` 或 `PYAGENT_HOME` 选择其他目录。[集中存储](centralized_storage.md)

`context.json` 提供下一轮的续接消息，`history.jsonl` 提供用户可见的聊天原文，`meta.json` 记录已完成的保存位置。重建起点 `baseline.json` 保存初始问答与来源，在首次完整轮次之前提供续接消息。`context.settings.json` 保存补充说明和记忆排除的后续更新。旧会话缺少该设置文件时，读取重建起点带入的设置或使用空设置。退出、中断或文件写入故障后可从上一次完整保存续接。后台进程、活动 MCP 连接和用户授权走当前会话的生命周期。

交互会话中的 `/trace session` 显示本会话的执行列表。`/trace turn 3 02` 展开第 3 个已保存聊天轮次的第 2 个步骤。列表按运行时间倒序显示，聊天编号沿用 `history.jsonl` 的提交顺序。留下明确会话标识的未保存轮次可以按完整轮次 ID 查询，后续保存的聊天轮次继续使用下一个编号。详见 [终端执行追踪](terminal_trace.md)。

两个离线示例都使用项目虚拟环境、模拟模型和系统临时目录。`conversation_sessions` 演示续接、按编号回查工具步骤，以及工作区移走后的离线查询。`conversation_context` 演示带入问答、补充说明和记忆排除，以及首次新回复前的续接。

```powershell
.\.venv\Scripts\python.exe -m examples.conversation_sessions
.\.venv\Scripts\python.exe -m examples.conversation_context
```

[会话、工作区与 MCP 首版设计](../superpowers/specs/2026-12-04-session-resume-workspace-extensions-design.md) · [会话追踪回查设计](../superpowers/specs/2026-12-05-session-trace-lookup-design.md) · [集中存储](centralized_storage.md)
