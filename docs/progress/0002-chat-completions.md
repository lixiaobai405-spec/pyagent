# 0002 · Chat Completions 协议适配

**完成范围**　新增 OpenAI Chat Completions 适配、工具与消息翻译、协议注册表，以及通用 `LLM_*` 配置。保留 Anthropic 默认协议和现有兼容变量，模型请求按所选协议使用对应凭据。

**验证结果**　199 项测试通过。使用 DeepSeek 兼容端点实测工具调用、结果回传和最终回答的闭环。

**2026-12-04 人工复验**　MiMo Flash 的 Chat Completions 路径完成真实工具调用。`read_file` 读取测试工作区的 `qa-result.txt`，Agent 返回 `QA_MARKER_382`。用量中两次模型请求均显示 `openai` 和 `completed`。其中一条请求的缓存明细缺失，费用标为未知。[人工验收与配置说明](../discussions/2026-12-04-online-acceptance.md)

**待验收**　OpenAI 官方端点和服务商之间的参数差异仍需分别验证。[协议说明](../mechanisms/llm_protocol.md) · [验收记录](../verification.md#openai-协议适配验收记录)。
