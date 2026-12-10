# 后台完成通知与审批阻塞实施计划

目标是同一用户轮继续执行已授权的工作，并在没有审批通道时停止重复 Shell 调用。使用现有会话、审批策略和工具结果协议，定时任务仍由独立事件轮接收。用户补充确认主会话的独立事件轮沿用会话审批模式。[已确认决策](../../adr/0003-separate-turn-origin-from-completion-notifications.md)

## 1. 保留轮次来源

- [x] 在 `tests/core/test_loop.py` 验证完成通知和到期定时任务同时出现时，用户轮只消费结果，定时任务留给 `poll_events()`。验证超长工具结果仍完整传递。
- [x] 在 `tests/integration/test_terminal_tui.py` 把混合用户轮回归改为期待 `no-prompt` 正常执行。在 `tests/integration/test_session.py` 验证独立事件轮即使由主线程轮询也无需读取审批。
- [x] 由 `core/events.py` 在用户轮延后定时任务，`core/loop.py` 以用户提交决定轮次来源。主会话处理队友消息时继续使用会话审批模式。

## 2. 审批失败收尾

- [x] 在定向集成测试模拟审批输入断开，证明同批第二条 Shell 只收到阻塞结果。下一次请求没有工具，模型即使再返回工具调用也直接收尾。
- [x] 在 `mechanisms/permissions.py` 和 `tools/executor.py` 明确区分审批不可用，`core/loop.py` 保留调用配对并收尾。已启动命令的非零退出码继续按既有流程处理。
- [x] 跑 `tests/core/test_loop.py`、`tests/integration/test_session.py`、`tests/integration/test_terminal_tui.py`、`tests/integration/test_memory_prompt.py`、`tests/integration/test_managed_session.py`、`tests/integration/test_terminal_trace.py` 和调度回归。

## 3. 真实验证与归档

- [x] 在原 Petclinic 工作区以 Sol 和 `no-prompt` 验证同轮收到后台标准 Maven 的结果后又成功派发定向 Maven。观察器按调用与任务编号记录通知、启动和退出码。
- [x] 更新权限、调度和记忆说明及进度索引，归档定向测试与真实运行。
