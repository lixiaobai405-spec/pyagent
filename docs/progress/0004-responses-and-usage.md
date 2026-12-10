# 0004 · Responses 协议与用量账本

**完成范围**　新增 `openai_responses`，支持工具结果配对和推理项目回放。新增请求级用量账本、轮次摘要、`/usage` 和无模型配置的历史用量查询。

**验证结果**　251 项测试通过。使用模拟 SDK 验证工具往返、计量、历史价格快照、并发写账和无密钥查询。

**2026-12-04 人工验收**　MiMo Flash 的 `openai_responses` 路径发出四次成功的模型请求，四次 `read_file` 均读取同一测试文件。模型持续请求同一工具，轮次因达到调用上限而结束，端到端用例未通过。四次请求均有输入和输出 token，缓存明细缺失，费用标为未知。见 [人工验收记录](../discussions/2026-12-04-online-acceptance.md)。

**2026-12-04 修复与复验**　续轮原样保留 `function_call`，继续按 `call_id` 回传结果。对 MiMo 的工具续轮加入使用已有结果的提示，并把只有推理项的空答复报告为会话错误。全量离线测试共 384 项通过，Responses 离线示例通过。真实 MiMo Flash 的三个独立单文件会话中，两个只读取一次并原样返回测试值，一个仍重复读取并触达本次测试的两轮上限。详见 [排查与复验](../discussions/2026-12-04-online-acceptance.md#排查与复验)。

**后续人工复核**　首次模型请求返回后触发 `EmptyResponsesOutputError`，没有执行文件读取。见 [第三轮验收记录](../discussions/2026-12-04-online-acceptance.md#验收状态)。

**2026-12-06 自动用量摘要**　每轮自动输出保留原用量标题，把模型明细压缩为输入 token、输出 token 和预估费用一行。显式用量和追踪查询沿用完整输出。804 项全量测试、90 项定向测试、用量示例和源码编译检查通过。用模拟请求复现了 Petclinic 截图中的两个 token 数和估算金额。[Petclinic 实战验证](../petclinic-dev/2026-12-06-terminal-display.md#实施与验收)

**待验收**　MiMo 真实 Responses 的空答复和工具续轮稳定性、实际账单仍待确认。[Responses 说明](../mechanisms/responses.md) · [用量账本](../mechanisms/usage.md) · [验收记录](../verification.md#responses-与终端用量账本2026-11-02)。
