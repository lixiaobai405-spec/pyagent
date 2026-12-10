# MiMo 搜索与本地网页读取

用户已确认先实现 MiMo 搜索工具和本地 web_fetch，独立搜索服务后续实现。主 Agent 保持默认 Anthropic，web_search 内部发送独立 Chat Completions 请求，禁止复制主会话历史。搜索后端通过 Protocol 定义接口，首版只有 MiMo 实现。

工具显式启用：ENABLE_WEB=true 或 --web。搜索固定调用小米官方按量 /v1 端点；优先使用 MIMO_SEARCH_API_KEY，仅当主端点也是小米官方按量地址时可复用主 api_key。独立模型默认 mimo-v2.6-flash、关键词上限1、请求关闭自动重试。不开启任何真实 API 验证。

web_search 返回结构化来源、搜索总结、截断和错误信息；强制搜索，返回注释来源而不是把回答当原始搜索证据。web_fetch 使用标准库请求公开 HTTP(S) 的 HTML/纯文本，不带凭据、不执行JS；每跳验证目标，拒绝私网地址，固定已验证IP连接以避免DNS重绑定，限制超时/重定向/字节/文本长度。

账本保存搜索请求模型费用与插件费用，旧记录兼容。plugin_usage 保存 tool_usage/page_usage；插件单价快照国内16元/1000次，以服务端tool_usage估算。缺失计量保留未知，已知部分仍汇总。用途 web_search，归属现有session/turn，不保存查询、网页正文或密钥。

测试以模拟SDK、HTTP响应、socket/DNS为主：工具往返、错误、调用用途与费用、旧账本、跨协议、公开地址校验、重定向和长度限制。中文文档与离线学习示例同步维护；启动脚本不改，真实搜索和控制台对账由用户随后执行。
