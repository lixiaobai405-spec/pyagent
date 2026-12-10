# Petclinic 主人搜索实测排查

- 类别：问题与排查
- 状态：已核实本轮执行行为和耗时分布，运行数据变化来源待核实
- 更新日期：2026-12-06
- 会话：`55029fe4122b4eb983962f81c577ee49`
- 轮次：`80dc05953ae74d88a745883eb3f60bd8`，北京时间 15:58:03 至 16:21:26，已中断
- 模型：`mimo-v2.6-flash`，使用 `anthropic` 协议

## 需求与实际结果

用户要求按整个名字的顺序字符搜索，可用 `F` 找到 `George Franklin`。前文还希望用 `Georg` 命中。`F` 本身能被原来的姓氏前缀逻辑命中，单凭这个例子无法区分旧逻辑、全名连续子串和允许跳字符的有序子序列。`Georg` 可以验证是否搜名字，`GFr` 可以区分连续子串与允许跳字符，`FrG` 可以检验是否保持顺序。

该请求出现在本地上下文归档 `4e8f5aa06e45425381b56e78dfa93770`，中断后没有写入已完成的会话历史。执行追踪记录 18 次 `bash`、14 次 `read_file`、2 次 `glob`、3 次 `todo_write`。核对 18 条 Shell 命令为读取、搜索或列举。没有文件编辑、写入、数据库更新或测试执行。轮次中断时，搜索功能仍未交付。

16:18:19 生成的上下文归档 `a0b1ee77f5014ddd98e5744e92fc617e` 保存了模型的待办。步骤 15 写成「子串/乱序字符匹配」，步骤 19 写成「乱序字符匹配」。这是已记录的需求理解偏差，当时尚未转化为代码。步骤 1 使用了 `Select-String` 不支持的 `-Recurse` 参数。步骤 4、9、13 打开了不存在的文件，步骤 27 猜错了消息文件路径。步骤 14、18、22、23 额外传入 `description` 或 `workdir`，审批之后在工具调用处报参数错误。步骤 22 到 24 连续三次搜索同一个文件，最终去掉额外参数后成功。终端统计的 9 次异常全部是工具错误或退出失败，18 次审批最终都通过。

## 耗时归因

对轮次 JSONL 的 `request_end.elapsed` 按用途求和。审批等待按每步 `waiting` 到 `approved` 的时间戳差累计，Shell 运行区间按 `process_start` 到 `tool_end` 累计。

| 区段 | 次数 | 合计 |
| --- | ---: | ---: |
| 主模型请求 | 20 | 636.6 秒，约 10 分 37 秒 |
| Shell 审批等待 | 18 | 601.3 秒，约 10 分 01 秒 |
| 记忆检索模型请求 | 20 | 89.5 秒 |
| 上下文摘要模型请求 | 2 | 66.2 秒 |
| Shell 启动后到结束 | 14 | 8.7 秒 |
| 其余本地处理 | — | 约 1.4 秒 |

第 3、8、10 步各等审批约 146、88、327 秒，启动进程后各用时约 0.6 秒。最后一次主请求等待 78.2 秒后中断，已计入主模型耗时。用量账本报告 234,772 个输入 token、21,861 个输出 token，部分用量未报告。现有追踪测到的是客户端请求总耗时，服务端排队、生成时间和传输耗时无法拆分。

## Agent 运行框架的问题

1. **每次主模型推进都同步查记忆。** `AgentLoop` 每次调用主模型前重建系统提示，`PromptBuilder` 只要存在可用记忆就会走 `MemoryRetriever`。本轮 20 次记忆请求和 20 次主请求一一对应。可以按当前用户轮次和记忆快照复用检索结果，并在记忆或排除设置变化时失效。[主循环](../../src/python_agent/core/loop.py#L48) · [提示组装](../../src/python_agent/core/prompts.py#L56) · [记忆检索](../../src/python_agent/mechanisms/memory/retrieval.py#L19)
2. **只读搜索反复走 Shell 审批，参数错误也在审批后才暴露。** 现有文件工具有 `glob` 和 `read_file`，常用的内容搜索要借助 Shell。`ToolExecutor` 在调用处理函数前先审批，未按工具 schema 检查额外字段。可补充有范围和输出限制的工作区只读搜索工具，并在审批前返回明确的参数错误。[文件工具](../../src/python_agent/tools/files.py#L104) · [执行顺序](../../src/python_agent/tools/executor.py#L28) · [Shell 参数](../../src/python_agent/tools/shell.py#L253)
3. **摘要失效和重复探索缺少收敛机制。** 两次摘要中的第二次用了 58.3 秒。实际归档显示，其中一份摘要返回的是「继续确认后再动手」和文字形式的 `<tool_call>`，缺少已知结论、失败步骤和下一步验收；代码直接把 `response.text` 接成后续参考上下文。主循环有 `MAX_TURNS`，对重复命令、重复参数错误和已有入口仍反复读取未做提前反馈。可在摘要遗漏关键状态时保留结构化的需求、已尝试命令、失败原因和验收条件，并为重复失败提供提前纠偏。[摘要与归档](../../src/python_agent/mechanisms/context/compaction.py#L28) · [主循环](../../src/python_agent/core/loop.py#L48)

## 运行数据核对

用本地只读 HTTP 请求验证 `3000` 和 `8081`。`/owners?lastName=Georg`、`rank` 和 `George%20Franklin` 仍显示未找到，`F` 均返回 `302 /owners/1`。两个端口的 `/owners/1` 都显示 `George Frank`，`Franklin` 当前也未命中。源目录和 `target/classes` 的 H2 初始化脚本哈希一致，其中示例姓氏是 `Franklin`。较早轮次 `eb7ea82f4df746f0a2b8f4d64e9d8c97` 的步骤 11 则实测过 `Franklin` 返回 `302 /owners/1`。当前服务里的记录与初始化文件存在差异，现有追踪无法确定是谁、以何种方式改变了运行数据。[控制器](../../../../learn/01-Spring-Petclinic/spring-petclinic/src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java#L95) · [初始化数据](../../../../learn/01-Spring-Petclinic/spring-petclinic/src/main/resources/db/h2/data.sql#L25)

本轮使用已保存的对话、上下文归档、执行追踪、用量账本、Git 差异及只读 HTTP 核对。没有重跑真实模型、重启服务或执行构建。结果可通过在 Petclinic 目录执行 `pyagent --trace-history 80dc05953ae74d88a745883eb3f60bd8` 回查。[终端执行追踪](../mechanisms/terminal_trace.md) · [此前等待中断](2026-12-06-mimo-request-interrupted.md)
