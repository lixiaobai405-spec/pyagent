# Tavily 搜索适配与服务用量执行计划

用户已确认接入 Tavily、保留 MiMo、配置切换后端并完善账本；不改主模型默认Anthropic，不进行真实API调用，不改真实.env，不Git提交。

**Architecture:** WEB_SEARCH_PROVIDER默认mimo，tavily使用独立HTTPS搜索API及TAVILY_API_KEY，不使用聊天模型或主密钥。web_fetch共用。账本新增service记录，模型token统计排除服务请求；credits按服务端报告，USD估算仅在显式配置每credit单价时计算，与CNY分开。

- [x] 1. 新增服务计量及Tavily行为测试，验证尚未实现时失败。
- [x] 2. 配置后端、独立密钥、basic/advanced深度及可选USD费率；实现固定官方HTTPS接口、来源规范化和生命周期。
- [x] 3. 完善服务记录与终端混合汇总，覆盖旧schema1/2、未知计量/价格、错误及写账失败边界。
- [x] 4. 完整AgentSession工具往返、MiMo保留、共用fetch及离线HTTP测试，默认不生成搜索答案、不自动升级深度、不自动重试/跨后端降级。
- [x] 5. 中文文档、离线示例、验收记录、独立审查；全套pytest、compileall与启动查询验证。

官方依据：POST https://api.tavily.com/search；Authorization Bearer；include_usage=true 返回usage.credits与request_id；基础搜索默认basic、include_answer=false、auto_parameters=false。使用标准库，不新增依赖。
