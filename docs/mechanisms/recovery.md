# Recovery（调用恢复）

## 目的

把可重试模型错误、等待和备用模型选择从主循环分离，让失败恢复拥有明确状态与上限。

## 实际入口

[`llm/recovery.py`](../../src/python_agent/llm/recovery.py)：`RecoveryState`、`RecoveryPolicy.call()`、`is_prompt_too_long_error()`。上下文错误的摘要处理位于 [`ContextManager.reactive_compact()`](../../src/python_agent/mechanisms/context/compaction.py)，由主循环协调。

## 数据流

`call(operation, state)` → 用 `state.current_model` 尝试调用 → 成功则清除连续过载计数 → `classify()` 判定异常是否可重试 → 可重试时按有上限的指数退避加少量随机抖动等待后重试 → 连续两次判为过载且设置了备用模型时切换 → 耗尽尝试次数抛出 `RuntimeError`。不可重试的普通异常直接上抛。

`classify()` 有明确 `status_code` 时只按该状态分类：429 判为限流；500/502/503/504/529 判为过载；其他明确状态直接上抛。无状态码时，先排除长上下文错误，再使用异常类名、明确的 HTTP/status 提示或限流/过载措辞兜底；任意 token 数字中的 429/529 子串不触发重试。连接类名包括 `APIConnectionError`、`APITimeoutError`、`ConnectError`、`ReadTimeout`。限流和连接错误只重试、不切换模型；只有过载才累计 `consecutive_529` 并可能降级。

耗尽重试仍抛出原接口的 `RuntimeError`，通过 `raise ... from last_error` 保留最后一次异常链。长上下文原异常直接传到主循环，避免被重试耗尽消息覆盖。

`is_prompt_too_long_error()` 识别同时含 `prompt` 与 `long` 的消息，以及 `maximum context length`、`reduce the length of the messages`、`context_length_exceeded`、`max_context_window`；默认完整输入模式直接报告上限并结束本轮。仅显式设置上下文预算时才尝试一次 `reactive_compact`。

## Python 学习点

`dataclass` 让一次执行的恢复状态显式化；高阶函数 `operation(model_name)` 隔离真正调用；注入 `sleep` 可在离线示例中记录等待而不耗时。`max_retries` 当前表示尝试次数总上限。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.recovery
```

[`recovery.py`](../../examples/recovery.py) 用 `FakeModel` 连续抛出两次固定过载错误，第三次成功，验证尝试顺序为主模型、主模型、备用模型；没有网络调用或真实等待。

## 边界

错误分类以 `status_code` 为主、类名和消息字符串为兜底，非标准服务或自定义异常仍可能识别不到。重试并不保证成功，也不表示整个会话持久恢复。工具异常由工具执行器处理，不能无条件套用模型重试策略，尤其有副作用的操作应避免盲目重复。
