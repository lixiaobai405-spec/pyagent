# OpenAI Responses API 适配

项目内部继续使用 Anthropic 风格消息块学习和开发；Responses 只是边界适配器。默认 `MODEL_PROTOCOL=anthropic`，原有 `openai` 仍表示 Chat Completions，新值 `openai_responses` 明确选择 Responses，不隐式切换。

## 阅读顺序

先读 `llm/client.py` 的统一接口，然后读 `llm/responses_translate.py` 的纯函数，再读 `llm/responses.py` 的 SDK 请求。最后看 `llm/providers.py` 的注册和 `bootstrap.py` 的组装。

| 内部格式 | Responses |
| --- | --- |
| system 参数 | instructions |
| 消息历史 | input 项目列表 |
| 工具 input_schema | 顶层 function 工具的 parameters |
| tool_use.id | function_call.call_id（不是项目自身 id） |
| tool_result.tool_use_id | function_call_output.call_id |
| max_tokens | max_output_tokens |
| 文本输出 | output 中 message.content 的 output_text |
| 拒绝 | refusal 转为用户可见文本 |
| 推理项目 | responses_item 块中原样保存，在下次请求按顺序回放 |

请求使用 `store=False`，完整历史由本地会话管理，不依赖 `previous_response_id`；请求 `include=["reasoning.encrypted_content"]`，在服务端不存储的模式下保留可回传推理项目。不能用自己拼写的文本伪造 reasoning 项目。

模型返回的 `function_call` 原样保存在内部 `tool_use` 块中，下一次请求把它连同对应的 `function_call_output` 回传。原始调用项保留自己的 `id`、`status` 和参数文本。本地工具执行与结果关联继续使用 `call_id`。

发往 MiMo 官方端点的 Responses 请求以工具结果结尾时，适配器在 `instructions` 中提示模型优先使用已有结果。结果已经足够就直接回答，确实需要刷新时可以再次调用。此提示用于减少无效的重复调用，线上重复行为仍可能出现。[MiMo Responses 文档](https://mimo.mi.com/docs/zh-CN/api/chat/responses-post)

函数 schema 显式 `strict=False`，沿用现有工具的可选参数语义；以后要开启 strict，需要逐个调整工具 schema。当前仅支持文本和 function tools，不实现内置网页搜索、文件上传、后台轮询或流式输出。

状态处理：completed 正常解析；incomplete/max_output_tokens 映射 max_tokens，避免解析和执行截断的工具 JSON；incomplete/content_filter 显示过滤提示；failed/cancelled/queued/in_progress 以及未知输出类型报错，防止被误当成执行完成。实际 SDK 返回前后由 usage 机制计量，解析失败仍有请求记录。

如果服务端报告 `completed`，但没有可见文本或可执行的工具调用，适配器报告 `EmptyResponsesOutputError`。例如，只有 `reasoning` 项的返回会将会话标为失败，已返回的用量仍计入账本。

切换示例（本项目默认仍使用 Anthropic）：

```dotenv
MODEL_PROTOCOL=openai_responses
LLM_BASE_URL=https://api.xiaomimimo.com/v1
LLM_MODEL=mimo-v2.6-flash
LLM_API_KEY=your-api-key
```

`OPENAI_API_KEY`、`OPENAI_BASE_URL` 也可作为当前协议的旧别名；`LLM_*` 优先，Anthropic 的旧别名不参与解析。`LLM_KEEP_REASONING` 仅控制 Chat Completions 的 reasoning_content；Responses 的 reasoning 项目始终保留用于正确回传。

运行 `.\.venv\Scripts\python.exe -m examples.responses_protocol` 查看离线工具往返翻译。`tests/llm/test_responses.py` 使用模拟 SDK 与正式 `AgentSession`，验证工具执行、结果配对、推理项目、状态及用量入账。MiMo 线上复验结果见 [第三轮人工验收记录](../discussions/2026-12-04-online-acceptance.md#排查与复验)。

官方参考：[Responses 工具调用](https://developers.openai.com/api/docs/guides/function-calling)、[Responses 迁移](https://developers.openai.com/api/docs/guides/migrate-to-responses)。
