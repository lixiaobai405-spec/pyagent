# 工作区集中存储

`--workspace` 决定 Agent 操作哪个项目。`--agent-home` 决定 Agent 到哪里读写运行数据。数据目录依次取显式 `--agent-home`、进程环境变量 `PYAGENT_HOME`、源码仓库内的 `.pyagent-path` 和用户目录下的 `.pyagent`。本机 `.pyagent-path` 指向 `D:\.pyagent`，该路径文件受 Git 忽略。

同一个用户数据目录下，`workspaces.json` 登记工作区 ID、根目录和可选名称。成功开始写入工作区数据或建立可保存的会话时登记。`--usage`、`--trace-history` 和只读列表可以查询已存在的条目。路径尚未登记时，只读操作返回空结果。

| 数据 | 工作区数据目录内的位置 |
| --- | --- |
| 模型和工具执行追踪 | `state/traces/` |
| 用量账本 | `state/usage/requests.jsonl` |
| 长期记忆 | `state/memory/` |
| 任务 JSON 和依赖 | `state/tasks/` |
| 大型工具结果和压缩前的快照 | `artifacts/tool-results/` 和 `artifacts/transcripts/` |

用户数据目录中的 `workspaces/<工作区ID>/` 是上述位置的共同根目录。运行中的命令仍以原工作区或已分配的 Git worktree（工作树）为准。上下文使用产物 ID 定位完整结果，Agent 通过受限的产物读取工具取回当前工作区的数据。

在项目根运行离线示例。示例使用系统临时目录。

```powershell
.\.venv\Scripts\python.exe -m examples.centralized_storage
```

设计和配置优先级见 [架构决策](../adr/0001-centralize-workspace-data.md)和[实施计划](../superpowers/plans/2026-12-04-agent-home.md)。
