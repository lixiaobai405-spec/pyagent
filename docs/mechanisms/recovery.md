# Recovery（调用恢复）

## 目的

把可重试模型错误、等待和备用模型选择从主循环分离，让失败恢复拥有明确状态与上限。

## 实际入口

[`llm/recovery.py`](../../src/python_agent/llm/recovery.py)：`RecoveryState`、`RecoveryPolicy.call()`、`is_prompt_too_long_error()`。上下文错误的摘要处理位于 [`ContextManager.reactive_compact()`](../../src/python_agent/mechanisms/context/compaction.py)，由主循环协调。

## 数据流

`call(operation, state)` → 用 `state.current_model` 尝试调用 → 成功则清除连续过载计数 → 429/限流或 529/过载错误进入退避等待 → 连续两次过载且设置备用模型时切换 → 耗尽尝试次数抛出错误。普通异常直接上抛。等待为有上限的指数退避，加少量随机抖动。

## Python 学习点

`dataclass` 让一次执行的恢复状态显式化；高阶函数 `operation(model_name)` 隔离真正调用；注入 `sleep` 可在离线示例中记录等待而不耗时。`max_retries` 当前表示尝试次数总上限。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.recovery
```

[`recovery.py`](../../examples/recovery.py) 用 `FakeModel` 连续抛出两次固定过载错误，第三次成功，验证尝试顺序为主模型、主模型、备用模型；没有网络调用或真实等待。

## 边界

错误分类目前依据异常类名和消息字符串，并非所有服务都适用。重试并不保证成功，也不表示整个会话持久恢复。工具异常由工具执行器处理，不能无条件套用模型重试策略，尤其有副作用的操作应避免盲目重复。
