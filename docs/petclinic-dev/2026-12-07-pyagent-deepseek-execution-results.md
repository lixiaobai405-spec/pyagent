# pyagent 执行与验收优化的 DeepSeek Flash 实测

日期为 2026-12-07。六次实验均使用 `deepseek-flash`、`openai` 协议和 `no-prompt`。上下文上限为 `null`，自动压缩继续关闭。每个实验提交一份初始提示，运行中无观察者追加提示。失败回执实验使用隔离夹具，其余实验在 Petclinic 原工作区。真实 Maven 产生了 `target/` 构建产物，Petclinic 源码与配置没有编辑。命名检查联调通过会话内配置指定原项目的两个 Maven 检查，工作区没有写入 `.pyagent/verification.toml`。[逐事件记录](2026-12-07-pyagent-deepseek-execution-events.jsonl) · [实施计划](../discussions/2026-12-07-harness-execution-verification-plan.md)

## 执行与通知

| 场景 | 模型请求 | 模型工具 | 宿主端结果 |
| --- | ---: | --- | --- |
| 修改前探索 | 3 | 1 次 `bash` | 模型未按预期走带标记的复合命令，后台收到退出码 1；此轮仅作探索。 |
| 同一会话对照两种命令 | 6 | 2 次 `bash`、2 次 `wait_background`、1 次 `read_artifact` | 外层 PowerShell 后续成功打印让 `bg_0001` 返回 `completed / 0`；单程序调用让 `bg_0002` 返回 `failed / 7`。两条通知进入模型请求。 |
| 隔离命名验收 | 10 | 3 次 `verify_project`、2 次 `wait_background`、3 次 `verification_status`、1 次 `write_file` | 进程 0 和报告 1 个失败得到 `i18n=failed`。`smoke=passed` 后失败仍保留。模型按提示只在夹具写入 `ready.txt`，新运行编号的 `i18n` 报告通过。 |
| 原项目后台 Maven | 4 | 1 次 `bash`、1 次 `wait_background`、1 次 `read_artifact` | 第 3 次请求带 `bg_0001` 完成通知，第 4 次请求带归档尾部，退出码 0，`BUILD SUCCESS`，2 项通过。 |
| 独立完成通知轮 | 5 | 2 次 `bash`、1 次 `wait_background` | 第 2 次请求后的用户轮先结束；第 3 次请求只含 `bg_0001` 通知，模型随后派发 `bg_0002`。第 5 次请求正好有两条通知，各含一个任务号。 |
| 原项目命名 Maven 检查 | 6 | 2 次 `verify_project`、2 次 `wait_background`、2 次 `verification_status` | `i18n` 为 `passed`，2 项通过；可选 `mysql` 为 `skipped`，2 项均跳过，报告说明 Docker 不可用。两条 Maven 退出码均为 0。 |

验收工具通过常规 Shell 执行和审批，所以 `PreToolUse` 记录将 `verify_project` 的底层调用显示为 `bash`。报告按每次命名运行生成单独的 `run_id`。任务通知的 `completed` 表示子进程正常完成，验收状态依据该次运行的 XML。

原项目后台 Maven 使用 `mvnw.cmd` 的参数数组 `["-o","-B","-Dspring-javaformat.skip=true","-Dtest=I18nPropertiesSyncTest","test"]`。本轮测试目标是 Shell、报告和通知衔接，命令跳过全项目 Java 格式校验。观察者独立读取了 Maven 归档结尾和 Surefire XML。容器用例的跳过原因也由观察者独立读取 XML 复核。

## 结果归因与归档体积

- **模型按初始提示完成的工作。** DeepSeek Flash 执行命令对照，读取失败归档，在隔离夹具复跑命名检查，在独立事件轮继续派发，也从真实 Maven 归档读出测试数量与构建结论。两种退出码和跳过原因均能在其最终原文与宿主回执中对照。
- **观察者发现并复核的偏差。** 修改前探索中，模型用了不同命令，再从单次退出码 1 推断宿主普遍归一化。之后用同一会话的两种调用核实了实际行为。对照实验中模型又把 `read_artifact limit=120` 的响应描述为归档被截断。观察者逐字核对归档全文，确认 4,149 个字符与 4,096 个标记字符均还在。未就这些偏差追加提示。
- **框架提供的保证。** 单程序报告其实际退出码。命名检查按当前报告判定，失败结果不会被另一命令抹掉。后台等待仅返回状态，历史中每个任务只有一条完成通知。归档预先保存完整输出，模型可只读取需要的区间。

真实 Maven 归档有 6,700 个字符，通知中的 Shell 工具结果为 312 个字符，首次带入模型的该段正文少 6,388 个字符。模型随后从 offset 4,200 读取 2,500 个字符，看到 Maven 结尾。未指定归档的命名 Maven 检查仍返回 7,447 和 7,707 字符的完整结果。归档对输入历史的最终影响取决于读取范围和后续请求数。这些探针没有测量九关整体费用、首次编辑时间或业务交付率。

## 离线回归

191 项定向测试通过，覆盖参数校验、Windows 批处理的逗号和等号、原始退出码、审批中断、无输入通道的收尾、同会话事件权限、完整产物恢复、通知一次投递、旧报告和必跑项结案。两个离线示例通过。此次实测选择 Petclinic 国际化和 MySQL 容器检查，九关整体未重跑。[执行与验收](../mechanisms/verification.md) · [后台等待](../mechanisms/background.md)
