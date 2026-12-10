# 用量账本：从请求到费用

Tavily扩展：schema3新增`record_type=service`的独立搜索记录，仅计量服务端credits，不混入模型token或token缺失次数。USD单价由用户可选配置；默认美元费用未知。终端分开汇总CNY模型/插件费用和Tavily credits/USD，不进行汇率换算；仍兼容schema1/2历史记录。读取 [网页机制](web.md) 与 `usage/services.py` 学习服务计量。

2026-11-03扩展：MiMo联网搜索请求在schema2中分别保存 `model_estimated_cost`、`plugin_usage`、`plugin_price`、`plugin_estimated_cost`。`estimated_cost`表示该请求模型与插件的合计，任一部分未知则合计未知；终端仍累计已知部分并显示插件费用拆分。schema1历史记录兼容，不重算既有账目。具体字段、费率与调用路径见 [网页机制](web.md)。

这个机制记录每次实际 SDK 请求，支持在终端查看 token 和人民币预估费用。它与主循环的 `state.total_tokens` 分开：后者用于原有 Goal 预算，账本包含主循环之外的辅助调用，避免为了增加统计而改变 Goal 行为。

## 阅读顺序

1. `models.py`：`TokenUsage`，`None` 表示没有报告，0 表示报告为零。
2. `normalization.py`：把三种 API 的 usage 变成统一结构。
3. `pricing.py`：官方 MiMo 国内实时价格与 `Decimal` 计费。
4. `store.py`：使用项目文件锁追加 JSONL，每行一个请求。
5. `recorder.py`：调用前计时，成功、异常都入账；`ScopedModel` 只绑定用途。
6. `service.py`：读取历史价格快照，按轮次、会话、日期汇总并生成终端文本。
7. `bootstrap.py`：显式组装组件，并为主对话、摘要、记忆、Goal、子 Agent、团队和工作流绑定用途。

## 数据流

`session 轮次 -> ScopedModel 用途 -> 协议适配器 -> recorder.request -> SDK -> 记录 usage -> 翻译响应 -> 原有循环`

记录发生在 SDK 返回之后、解析工具参数之前。因此即使后续 JSON 解析失败，已发生的请求仍入账。OpenAI 参数兼容重试、主循环退避、输出截断升级、备用模型请求各自生成记录。SDK 自动重试关闭，避免发生不可见请求。

CLI 用量账本位于用户数据目录内 `workspaces/<工作区ID>/state/usage/requests.jsonl`，退出后仍保留；新进程生成新 session_id，每个用户轮次生成 turn_id，每次请求有独立 request_id。团队线程继承创建时的上下文，后续后台请求仍归创建轮次。后台尚未完成时，自动轮次摘要只是当时快照；稍后使用 `/usage turn` 或 `/usage session` 查看更新。调度唤醒会生成新的轮次。

`ContextVar`（上下文变量）用于隔离异步任务和线程的归属信息；不能使用一个全局“当前用途”变量，否则并行工作流会互相覆盖。

## 计量语义

- 内部 `input_tokens` 是输入总量，包含缓存读取和缓存创建。
- Anthropic：总输入 = `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`；缺失或 null 的可选缓存字段按未使用缓存处理（0），与 SDK 的可选字段默认值一致。若报告 `output_tokens_details.thinking_tokens`，单独保留推理明细。
- Chat Completions：输入总量使用 `prompt_tokens`，缓存数使用 `prompt_tokens_details.cached_tokens`。
- Responses：输入总量使用 `input_tokens`，缓存数使用 `input_tokens_details.cached_tokens`。
- 推理明细是输出总量的子集，只展示、不另收费；不要用 `len(reasoning_content)` 估算 token。
- 失败或中断且没有拿到 usage 时，记录未知，不能当成免费。账本不是服务商扣款账单。

## 价格

初版内置 MiMo 国内按量实时价格，快照版本 `xiaomi-cn-realtime-2026-10-21`，单位 CNY / 1,000,000 token：

| 模型 | 输入未命中 | 输入命中 | 输出 |
| --- | ---: | ---: | ---: |
| mimo-v2.6-flash | 1.00 | 0.02 | 2.00 |
| mimo-v2.6-pro | 3.00 | 0.025 | 6.00 |
| mimo-v2.6-pro-ultraspeed | 30.00 | 0.25 | 60.00 |

只有 HTTPS 官方 `api.xiaomimimo.com` 的已知模型匹配该价格；未知模型、第三方转发、Token Plan、批量接口不套用此表。中国大陆人民币按量账户使用此配置；海外美元账户需要另行价格配置。若返回非零 `cache_creation_input_tokens`，因小米未明确该字段计费语义，本版费用标为未知。价格变化后修改 `pricing.py` 的版本与单价，新请求使用新版本，历史记录不重算。

公式：`((总输入 - 缓存读取) * 输入价 + 缓存读取 * 缓存价 + 输出 * 输出价) / 1,000,000`。例如输入10000、缓存8000、输出2000，Flash 费用为 ¥0.00616。金额使用 Decimal，不逐请求四舍五入后再求和。输出8位小数。

官方资料：[小米价格](https://mimo.mi.com/docs/en-US/price/pay-as-you-go)、[小米 Anthropic usage](https://mimo.mi.com/docs/en-US/api/chat/anthropic-api)、[Anthropic 缓存计量](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)。MiMo 兼容端点的实际字段语义尚未用真实请求验收；接入后应与控制台核对。

## 终端使用

每轮有请求时自动打印请求和失败次数，随后一行显示输入 token、输出 token 和预估费用。计量全缺时显示「未知」，可汇总部分标为「部分已报告」或「部分已知」。独立搜索服务、联网插件和账本写入警告仍有各自的提示。

在交互模式输入以下命令查看明细：

```text
/usage
/usage turn
/usage session --details
/usage today
/usage all --details
```

`turn` 是最近一次模型执行轮次，`session` 是当前进程会话，`today` 是上海时区当天，`all` 是当前工作目录历史。`--details` 显示每个请求的用途、实际模型、协议、token、费用、状态、ID。

退出后，不需要密钥即可查询；不会读取 `.env` 或创建模型客户端：

```powershell
.\start.cmd --usage today
.\start.cmd --usage all --details
.\start.ps1 --workspace D:\your-project --usage all
```

请求明细不保存提示词、模型正文、工具参数、密钥或异常正文，仅保存异常类名。写入失败给出警告，不能因此重新调用模型，否则可能重复收费。损坏账本查询明确失败，自动摘要读取失败不影响已产生的模型结果。跨进程互斥保证正常并发追加，不承诺断电级事务恢复。

## 离线学习与边界

运行 `.\.venv\Scripts\python.exe -m examples.usage`，在临时目录创建假请求，查看自动摘要和详细查询，验证 ¥0.00616 的计算。并发写账用例见 `tests/mechanisms/test_usage.py`。示例不联网。

账本记录通过正式三个协议适配器发生的请求。直接注入 `model=` 的外部模型实现和外部 `evaluator=` 自己发出的请求不受项目适配器控制，初版不会推测其消耗；学习示例应显式使用 recorder，或注入模拟 SDK client 验证正式路径。账本只覆盖本项目进程，不包含其他程序使用同一个 key 的消费。网页、完整 Trace、按预算中止、服务商余额同步不在本版范围内。
