# Goals：目标与停止判断

## 目的与入口

模型暂时停止调用工具，不代表用户的完成条件已经满足。GoalController（目标控制器）把“当前回复结束”和“目标完成”分开：独立 evaluator（评估器）根据对话中的证据，决定是否继续。

```python
from python_agent.mechanisms.goals import GoalController, PromptGoalEvaluator

controller = GoalController(PromptGoalEvaluator(model, model_name=None))
controller.set_goal("测试退出码为 0", tokens_at_start=0)
decision = await controller.evaluate_after_turn(messages, background_running=False)
```

`PromptGoalEvaluator(model, model_name=None, max_tokens=512)` 只调用 `ModelClient.complete()`；无 SDK 初始化、工具执行或环境变量读取。

## 文件与数据流

| 文件 | 职责 |
| --- | --- |
| `models.py` | `GoalState/GoalEvaluation/StopDecision/GoalError` 与限额 |
| `evaluator.py` | 最近对话和工具结果序列化、模型评估、严格 JSON 校验 |
| `controller.py` | 当前目标、状态事件、停止决策、清除和恢复 |

`set_goal()` 创建实例内的 `GoalState`，记录完成条件、创建时间、评估次数和 token（词元）起点。每次主 Agent 完成一个 turn（轮次）后调用 `evaluate_after_turn()`；有后台任务时先返回 `defer`，不进行评估。

评估器通过 `asyncio.to_thread()` 调用同步模型接口，避免阻塞事件循环。它将完成条件和最近对话打包为 JSON 输入数据，要求模型依据已有命令结果判断，而不是假定命令已经成功。解析结果必须含布尔值 `ok` 与非空 `reason`；`ok` 和 `impossible` 不能同时为真。

| `StopDecision.action` | 含义 |
| --- | --- |
| `allow` | 没有目标，允许结束 |
| `defer` | 后台工作尚未结束，稍后评估 |
| `block` | 条件未满足，继续 Agent 工作 |
| `limit` | 连续阻止次数超过上限，保留目标并交还控制权 |
| `achieved` | 条件满足，记录成功并清除当前目标 |
| `failed` | 明确无法完成，记录失败并清除目标 |
| `error` | 评估器异常，保留目标和原因 |

默认最多连续阻止 8 次，第 9 次未满足返回 `limit`。开始处理新的用户问题时调用 `begin_query()` 重置连续计数；不会清除目标。`status(current_tokens=0)` 提供文本状态，`clear(reason="cleared")` 主动结束目标。

`GoalController.restore(evaluator, events, block_cap=8)` 从最后一个 `goal_status` 事件恢复目标是否仍活跃。沿用原语义：恢复后评估次数、计时和 token 起点重新开始，不伪造历史成本。

## Python 知识

- `dataclass`（数据类）：用明确字段表达状态；评估结果和停止决策使用 `frozen=True`，避免被误修改。
- async/await（异步等待）：主循环等待判断，模型的同步 I/O 放在线程中运行。
- dependency injection（依赖注入）：控制器只要求评估器提供异步 `evaluate()`；测试可注入固定结果，正式运行使用 `PromptGoalEvaluator`。
- 事件记录：`events` 与 `last_status` 都属于控制器实例；恢复读取事件，不依赖全局会话。

## 边界与离线示例

评估器只能根据输入证据判断，不能运行测试或检查磁盘。主循环负责把工具结果放进对话，也负责执行 `block/limit/error` 等动作。目标本身不会授权危险命令，权限仍由工具层决定。异常不会被误报为成功；未满足达到上限也不会被当成目标完成。

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m examples.goals
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_goals.py
```

示例使用正式控制器和提示词评估器，模型返回预设离线响应，不请求真实 API。实现改编自 MIT 许可的 `learn-claude-code/s17_goal_loop`；来源见 `LICENSE` 与 `NOTICE.md`。
