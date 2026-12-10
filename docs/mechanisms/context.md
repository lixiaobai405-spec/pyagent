# Context（上下文）

## 终端中的会话上下文

在终端输入 `/context` 或 `/help` 可查看命令。以下命令在交互会话中本地执行，不调用模型，也不形成聊天轮次。普通 `pyagent` 启动的临时会话支持补充说明。记忆排除和重建需要用 `pyagent --sessions new`、`open` 或 `continue` 进入已保存会话。

| 命令 | 作用 |
| --- | --- |
| `/context set "开发端口改为 8801"` | 设置或替换当前会话的一份补充说明 |
| `/context show` | 查看当前说明 |
| `/context clear` | 清除当前说明 |
| `/context memory list` | 查看工作区记忆的启用和排除状态，以及指向已删除或已合并记录的排除项 |
| `/context memory exclude <记忆ID>` | 按稳定 ID 排除当前工作区的一条记忆 |
| `/context memory restore <记忆ID>` | 移除本会话的排除，之后按工作区记录的状态判断能否召回 |

补充说明在下次请求时作为单独的会话背景加入提示词。当前用户请求中的明确指示优先。临时会话的说明随退出失效，已保存会话中的说明和排除项在命令成功时立即保存，并随会话续接。更新说明不会改写历史聊天，旧问答中的表述仍会保留。要只保留部分问答，可以重建会话。

记忆排除同时过滤主模型收到的记忆目录和正文，以及召回辅助模型收到的候选记录。工作区的记录状态、自动提取和整理继续按工作区规则处理。排除针对记录 ID，已带入问答里的文字仍会随问答进入上下文。编辑记忆沿用原 ID 时排除继续生效，合并生成的新 ID 按工作区状态参与召回，可再单独排除。也可用 `restore` 移除已失效的排除项。[工作区记忆](memory.md)

## 选择问答并重建

| 参数示例 | 作用 |
| --- | --- |
| `/context rebuild --keep 1-3,6` | 带入本会话新产生的第 1 至 3、6 轮已保存问答 |
| `/context rebuild --keep-imported 2 --keep 1` | 带入重建起点里的「带入 2」和本会话新产生的第 1 轮 |
| `/context rebuild --keep none` | 以零条历史问答建立重建起点 |
| `/context rebuild --keep 1 --without-note` | 带入第 1 轮，同时跳过会话补充说明。默认带入当前说明 |
| `/context rebuild --keep none --exclude-memory <记忆ID>` | 为新会话追加排除项。可重复指定，继承的排除项也会保留 |

用 `pyagent --sessions history <会话ID>` 核对编号。`--keep-imported` 对应「带入」编号，`--keep` 对应「第 N 轮」。至少指定其中一项，每项可使用逗号和连字符表示编号与范围。入选材料按原显示顺序带入，先带入材料，再带当前会话的新问答。再次重建仍保留每条问答最初的会话和轮次。

终端预览显示来源会话、每条入选问答的原文与来源、补充说明、记忆召回范围和排除项。预览会过滤终端控制字符，并按实际状态提示切换时将结束的 Goal（目标）、空闲队友、活动的 MCP（模型上下文协议）连接和临时定时任务。输入 `y` 确认，直接回车取消。确认时会重新检查运行中的轮次、后台命令、队友工作、待审批事项和待处理的异步结果。取消、检查未通过或初始化失败时可继续使用原会话。工作区持久定时任务继续按既有规则调度。

确认成功后显示新会话 ID，沿用当前工作区和模型配置，并复用 `/model use` 的会话交接和写锁。新会话以选中的用户原文与最终回复为起点，此后按完整消息历史运行。旧工具调用、工具结果和压缩摘要仍按原会话资料回查。第一次新回复之前即可 `open` 或 `continue`，新产生的问答从第 1 轮开始保存。带入问答的追踪按原会话与原轮次查询。[会话续接与聊天历史](conversation_sessions.md)

## 默认完整输入与手动压缩

普通 CLI 会话将现有历史和每个工具的返回正文送入下一次主模型请求，包括较早的调用和配对结果。单批字符数、历史消息条数和总字符数均不会触发裁剪、归档替换或模型摘要。模型可用工具中也没有主动压缩入口。服务端报告上下文过长时，本轮以错误结束。

主循环在用户轮次或事件轮次开始时读取一次本机时间。系统提示词中的 `Turn start time` 在该轮的工具往返、模型重试和输出续写中复用。新的用户轮次或事件轮次重新采时。固定这一字段可减少输入前缀变化，实际缓存用量以服务商返回为准。[短工具链回归](../petclinic-dev/2026-12-08-pyagent-turn-time-cache.md)

`read_file` 和 `read_artifact` 在省略区间时返回完整文本；后者可读取旧会话已经生成的工作区归档。显式传入范围时按所请求的部分读取。Shell 保留原有退出码、标准输出和标准错误的文本格式，正文没有 50,000 字符上限。终端追踪仍有独立显示和日志上限。

`read_artifact(reference=..., offset=..., limit=...)` 在选中的正文后附 `Archive range` 回执，包含 `start`、`end`、`total_chars` 和 `next_offset`。字符从零开始，区间左含右不含，采用 Unicode 字符位置。也可用 `tail` 读末尾，或用 `query` 和 `max_matches` 进行区分大小写的字面搜索，读取时可选 `offset` 继续。省略选项时仍返回未包装的全文。

集中存储可用时，`bash` 或 `verify_project` 可显式设置 `output_mode="archive"`，保存本次完整 Shell 结果并在会话中返回产物编号和 `output_chars`。可按编号读取全文或指定字符区间。省略 `output_mode` 时继续直接返回全文。手动读出的原文仍随完整历史进入后续请求。[执行与验收](verification.md)

用户输入 `/compact` 可主动切换为摘要。该命令先归档历史，再用预算处理后的材料生成摘要。旧会话保存的指针或摘要仍按原格式续接。新产生的工具结果在后续请求中完整保留。

## 实际入口

- [`context/compaction.py`](../../src/python_agent/mechanisms/context/compaction.py)：`ContextManager.prepare()`、`compact()`、`reactive_compact()`。
- [`context/budget.py`](../../src/python_agent/mechanisms/context/budget.py)：`ContextBudget.tool_result_budget()`、`snip_compact()`、`micro_compact()`、`fit_tool_results()`。
- [`context/outputs.py`](../../src/python_agent/mechanisms/context/outputs.py)：`ToolOutputStore` 保存输出，`TranscriptStore.write()` 归档原始消息。

## 数据流

普通 CLI 启动时 `ContextManager.limit` 为 `None`，`prepare()` 原样保留消息。Python 调用者显式构造带正数字符预算的管理器时，仍可使用原有的预算、归档和摘要流程。手动 `compact()` 保留当前用户请求，生成的摘要标记为参考资料。

## Python 学习点

`messages[:] = ...` 保持外部列表引用；序列化字符数估算预算；`Path` 与 JSONL 保存可追溯数据。摘要模型通过依赖注入替换，裁剪逻辑本身可确定性执行。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.conversation_context
.\.venv\Scripts\python.exe -m examples.context
```

[`conversation_context.py`](../../examples/conversation_context.py) 在系统临时目录运行正式终端入口和模拟模型，演示补充说明、记忆排除、选择问答重建，以及首次新回复前的续接。

[`context.py`](../../examples/context.py) 验证 234,000 字符的工具正文保持完整，再显式压缩并检查临时归档。

## 边界

完整历史会增加输入用量、请求体积和会话快照大小。服务商的上下文窗口仍然生效。搜索和代码库地图按各自的契约提供命中片段或概览，读取整个源文件用 `read_file`。手动摘要可能丢失事实，其内容不产生新授权。
