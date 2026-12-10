# pyagent 轮次开始时间与缓存前缀

- 类别：问题与排查
- 更新日期：2026-12-08
- 状态：修复与离线验证完成，DeepSeek 服务端对照等待余额恢复

## 修复范围

一次 `AgentLoop.run()` 开始时只读取一次本机时间。构建系统提示词时传入该时间，显示为 `Turn start time`。同轮工具往返、模型重试和输出续写复用该值。下一次用户请求或事件唤醒进入独立轮次时重新采时。轮次时间保存在主循环的局部变量中。[主循环](../../src/python_agent/core/loop.py#L54) · [上下文机制](../mechanisms/context.md#默认完整输入与手动压缩)

## 短工具链对照

分别用修改前保存的主循环与提示词源码、修改后的源码运行同一短工具链。模型请求通过 OpenAI Chat Completions 适配器发送到本地内存中的模拟 HTTP 传输。三次请求依次触发读第一个文件、读第二个文件和最终回复。两组用相同的临时工作区、工具定义、模型回复和逐秒推进的测试时钟。以逐项序列化后的 `messages` 比较相邻请求，从第一字节开始计算共同前缀。这些字节表示可以完整匹配的请求前缀，DeepSeek 缓存 token 以服务端使用量为准。

| 相邻请求 | 修改前共同前缀 / 上一请求 | 修改后共同前缀 / 上一请求 |
| --- | ---: | ---: |
| 第 1 → 2 次 | 1,605 / 2,676 字节 | 2,679 / 2,679 字节 |
| 第 2 → 3 次 | 1,605 / 2,927 字节 | 2,930 / 2,930 字节 |
| 上一请求完整保留为前缀 | 0 / 2 次 | 2 / 2 次 |

通过 DeepSeek 官方端点发送一次极短请求进行真实对照预检，返回 HTTP 402、余额不足。两组真实缓存用量均未取得，也未继续发送对照请求。Petclinic 多院区开发任务处于原暂停状态。[前次用量和根因](2026-12-08-veterinary-platform-one-run-result.md#输入缓存排查)

## 定向回归

新增的回归在旧代码上因同一轮的系统提示时间不同而失败，修复后通过。测试覆盖同轮两次工具调用、随后独立的事件轮次和下一次用户轮次。下列定向测试共 74 项通过。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/core/test_loop.py tests/core/test_recovery.py tests/core/test_recovery_boundaries.py tests/integration/test_execution_receipts.py tests/integration/test_memory_prompt.py
.\.venv\Scripts\python.exe -m examples.context
```
