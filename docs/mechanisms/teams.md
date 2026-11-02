# Agent Teams：持久队友、邮箱与审批协议

每个队友拥有独立模型历史和线程，通过持久 JSONL 邮箱协调。任务归属决定其工具工作目录；计划审批与任务版本绑定，使旧任务审批不能授权新任务写入。

## 阅读顺序

1. `teams/models.py`：实例级成员、审批和线程状态。
2. `teams/mailbox.py`：`MessageBus.send/read_inbox/peek/wait`；保留 `.mailboxes/<name>.jsonl` 格式。
3. `teams/protocols.py`：请求 ID、请求方向、任务版本、计划审批和关机协议。
4. `teams/teammate.py`：工具组合、模型 turn、审批写入门禁、idle（空闲）认领和退出清理。
5. `teams/tools.py`：Lead（协调者）工具定义。
6. `teams/service.py`：公开服务与依赖组装。

## 组合边界

```python
team = TeamService(
    root, tasks, worktrees, model,
    base_tools_factory=base_tools_factory,
    executor_factory=executor_factory,
    stop_event=stop_event,
    max_turns=40,
)
team.spawn_teammate("reader", "researcher", "分析输入", task_id=task.id, require_plan=True)
events = team.drain_events()
team.review_plan(request_id, approve=True, feedback="可以执行")
team.close()
```

`model.complete(messages, *, system, tools, max_tokens)` 返回共享 `ModelResponse`。`base_tools_factory(cwd_callable)` 提供文件与 shell 工具；cwd callable 每次检查任务绑定，未认领任务时不能访问工作区。`executor_factory(tools)` 必须返回 `.execute(ToolCall)` 执行器，统一处理权限和 hooks（钩子）；包括任务、消息、计划工具在内的所有允许调用都经此执行器。

计划状态 required/pending/rejected 时禁止 `bash/write_file/edit_file`，也禁止完成任务。仅 Lead 对当前 request ID、owner、task ID 和 work version 的有效响应可更新门禁。认领、释放和变更任务都会使旧审批失效。自定义具有写入能力的新工具需要同步扩展门禁或在公共权限执行器中约束。

无初始任务的队友可以先交流，空闲后自动认领已解除依赖的任务。最终文本、空闲通知、错误、计划请求和关机响应交付给 Lead。正常关机、模型异常、turn 上限和服务关闭都会释放未完成任务，并清理队友运行状态。`close()` 能唤醒空闲等待并等待线程退出；已经进行中的同步模型调用需由模型客户端的超时限制，Python 线程不能强制中断外部阻塞调用。

邮箱字段 `from/to/content/type/ts/metadata` 保持不变；读取会消费消息。文件锁防止跨进程读写相互覆盖，条件变量负责本进程唤醒，并定期检查其他进程写入。

## 离线学习和验证

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m examples.teams
.venv\Scripts\python.exe -m pytest tests/mechanisms/test_teams.py -q
```

示例用脚本化离线模型与普通工具执行器驱动正式组件，在临时目录展示“提交计划 → Lead 审批 → 完成任务 → 关机”；不会读取 `.env` 或调用真实模型。
