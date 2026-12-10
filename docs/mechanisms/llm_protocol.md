# LLM Protocol（模型协议）

## 目的

把内部消息格式和服务商线上协议分开：会话、工具、记忆等机制只面向 `ModelClient` 与 `ModelResponse`，认证和请求/响应结构留在 `llm/` 适配器内。增加一种协议时，机制层不需要改动。

## 实际入口

- [`llm/client.py`](../../src/python_agent/llm/client.py)：`ModelClient` Protocol，`bootstrap.py` 只依赖这个接口。
- [`llm/anthropic.py`](../../src/python_agent/llm/anthropic.py)：Anthropic Messages 适配器；`AnthropicModel.complete()` 原样发送内容块，并把 SDK 响应规范化成内部格式。
- [`llm/openai.py`](../../src/python_agent/llm/openai.py)：OpenAI Chat Completions 适配器；`OpenAIModel.complete()` 组装请求、调用 SDK，响应交给翻译层。`create_client()` 在函数内导入 SDK。
- [`llm/translate.py`](../../src/python_agent/llm/translate.py)：纯函数翻译，`to_openai_tools()`、`to_openai_messages()`、`from_openai_response()`，不做 I/O。
- [`llm/providers.py`](../../src/python_agent/llm/providers.py)：静态注册表 `PROVIDERS` 与 `provider_for(settings)`；`bootstrap.create_components()` 按 `Settings.protocol` 取得 `create_client` 和 `create_model`。
- [`config.py`](../../src/python_agent/config.py)：`Settings.protocol`、`Settings.keep_reasoning` 以及变量别名解析。

## 配置

| 配置 | 含义 |
| --- | --- |
| `MODEL_PROTOCOL` | `anthropic`（默认）、`openai`（Chat Completions）或 `openai_responses`；其它值报 `ConfigError`，不做隐式推断 |
| `LLM_MODEL` | 主模型名称；旧名 `MODEL_ID` |
| `LLM_API_KEY` | API 密钥；旧名按协议取 `ANTHROPIC_API_KEY` 或 `OPENAI_API_KEY`，另一协议的旧名不读取 |
| `LLM_BASE_URL` | 可选兼容服务地址；旧名按协议取 `ANTHROPIC_BASE_URL` 或 `OPENAI_BASE_URL`，另一协议的旧名不读取；留空使用 SDK 默认端点 |
| `LLM_AUTH_TOKEN` | 认证 token；旧名 `ANTHROPIC_AUTH_TOKEN`（仅 Anthropic 协议） |
| `LLM_KEEP_REASONING` | 默认 `true`；仅控制 Chat Completions 的 reasoning_content，Anthropic thinking 块和 Responses reasoning 项目始终保留 |

旧名解析按变量名排序：`LLM_*` > 当前协议自己的旧名；另一协议的旧名永不参与解析。例如 `protocol=openai` 时凭据只取 `LLM_API_KEY`、`OPENAI_API_KEY`，不会读取 `ANTHROPIC_API_KEY`，避免把凭据和端点交叉使用。优先级按变量名而不是来源判断，所以即使旧名来自进程环境变量，`.env` 中的 `LLM_*` 仍然生效；只有同名变量才是进程环境变量覆盖 `.env`。模型名只有 `LLM_MODEL` > `MODEL_ID` 两个名字。配置只读取 `--env-file` 指定的一个文件，不向父目录搜索。

## 数据流

新增 Responses 的项目列表翻译、状态和推理回放见 [Responses 机制](responses.md)，离线运行 `python -m examples.responses_protocol`。三个适配器在实际 SDK 请求边界接入 [用量账本](usage.md)，无需在主循环中猜测费用。两种 OpenAI API 共用 `OPENAI_*` 旧配置别名，保留默认 Anthropic。

`bootstrap` → `provider_for(settings)` 取得 `Provider` → 创建 SDK client 与 `ModelClient` → 主循环调用 `complete(messages, system, tools, max_tokens, model)` → 适配器翻译请求 → SDK 请求 → 响应翻译回 `ModelResponse`。

`llm/translate.py` 的翻译规则：

| 内部格式 | OpenAI Chat Completions |
| --- | --- |
| 工具 `{name, description, input_schema}` | `{"type": "function", "function": {"name", "description", "parameters"}}`；`input_schema` 为空时补空对象 schema |
| system | 首条 `role: "system"` 消息；空字符串不发送 |
| assistant 的 `text` 块 | 拼接为 `content`；只有工具调用时 `content` 为 `null` |
| assistant 的 `tool_use` 块 | `tool_calls`，`arguments` 是 JSON 字符串（`ensure_ascii=False`） |
| user 消息里的多个 `tool_result` | 拆成多条 `role: "tool"`，带 `tool_call_id`，并排在同一轮文本之前 |
| 响应 `content` | `text` 块 |
| 响应 `reasoning_content` | `thinking` 块（`keep_reasoning` 开启时） |
| 响应 `tool_calls` | `tool_use` 块，`arguments` 解析成 dict |
| `finish_reason` | `stop`→`end_turn`、`tool_calls`→`tool_use`、`length`→`max_tokens`、`content_filter` 或未知→`end_turn` |
| `usage.prompt_tokens` / `completion_tokens` | `input_tokens` / `output_tokens` |

`finish_reason == "length"` 时 `arguments` 已被截断，不再是合法 JSON，翻译层直接丢弃该次响应的工具调用，`stop_reason` 记为 `max_tokens`；这是 OpenAI 路径的行为，Anthropic 适配器原样返回内容块，不做这项过滤。主循环第一次遇到 `max_tokens` 时把预算从 8000 升到 16000 重试一次（`core/loop.py`）；16000 仍被截断时，保留已返回的文本并追加 `Continue from the previous response. Do not repeat completed work.` 继续生成；累计续写两次仍被截断才以 `limit` 结束，避免把坏 JSON 交给工具执行器。

## reasoning_content

DeepSeek 等兼容服务在请求带 `tools` 时，要求把历史助手消息中的思考内容完整回传为 `reasoning_content`；缺失会返回 400。因此适配器把响应的 `reasoning_content` 保留为内部 `thinking` 块，并在翻译历史时写回助手消息，`LLM_KEEP_REASONING` 默认为 true。关闭后既不会把响应的思考内容写入历史，也不会把历史 `thinking` 回传给服务端，只适用于不调用工具的场景或不需要该字段的非 DeepSeek 服务；需要工具调用时应保持开启。该开关只作用于 OpenAI 适配器；Anthropic 适配器不读取它，thinking 块始终随历史原样回传。

## Python 学习点

`Protocol` 定义最小接口，注册表用 dataclass 加普通导入显式选择实现，避免动态模块查找；翻译层保持纯函数（消息进、dict 出），可以脱离网络单独测试；SDK 在 `create_client()` 内延迟导入，示例和测试不触碰 SDK 也能运行。工具参数在 Anthropic 是对象、在 OpenAI 是 JSON 字符串，这是两种协议最实质的差异，翻译层把它显式化。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.openai_protocol
```

[`openai_protocol.py`](../../examples/openai_protocol.py) 用假 client 替换 `chat.completions`，构造一段带工具调用和工具结果的历史，打印翻译后的四条请求消息，以及响应映射出的 `stop_reason` 和工具调用。示例不导入 `openai` SDK，没有网络请求和凭据。

## 边界

- 没有流式输出：`complete()` 一次返回完整响应，主循环不消费增量。
- 只支持文本与工具：图片、文档等内容块没有翻译，`tool_result` 内的非文本内容会被忽略。
- `max_tokens` 兼容垫片只在服务明确拒绝 `max_tokens`（错误消息含 `max_completion_tokens`）时改用 `max_completion_tokens` 重试一次，不覆盖其他参数差异。
- 协议在进程启动时由 `Settings` 固定，运行中修改 `MODEL_PROTOCOL` 不会生效，不能热切换。
- 不暴露 `temperature`、`tool_choice` 等采样与选择参数，请求使用服务端默认值。
- `reasoning_content` 是 DeepSeek 约定；其它服务若使用不同字段名（如 `reasoning`）需要另做适配。
