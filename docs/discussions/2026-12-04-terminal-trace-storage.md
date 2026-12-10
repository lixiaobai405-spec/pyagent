# 终端追踪的文件粒度与保存位置

- **类别**　功能现状
- **状态**　已核实
- **更新日期**　2026-12-04

## 结论

- 默认开启追踪时，每个执行轮次使用一个独立的 `.traces/<轮次ID>.jsonl` 文件。同一个终端、同一个 `pyagent` 会话中，分三次提交普通任务会生成三个轮次文件。同一次任务里的多次模型调用和工具执行归入同一个轮次。
- `.traces/` 位于 Agent 工作区根目录。通常使用启动 `pyagent` 时所在的目录，显式传入 `--workspace` 时以指定目录为准。仅当工作区选为 `python_agent` 源码目录时，追踪才写入源码目录。
- 会话中用 `/trace list` 查看轮次 ID。退出后可在原工作区运行 `pyagent --trace-history list`，也可在命令中用 `--workspace` 指定原工作区。

## 依据

- [终端执行追踪](../mechanisms/terminal_trace.md#查询执行记录)
- [会话进入轮次的代码](../../src/python_agent/core/session.py#L47)
- [工作区默认值](../../src/python_agent/cli.py#L16)与[追踪文件路径](../../src/python_agent/mechanisms/trace/store.py#L31)
