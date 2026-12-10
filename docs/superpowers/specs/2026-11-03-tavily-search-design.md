# 双搜索后端设计

批准范围：MiMo与Tavily通过配置选择，工具签名保持web_search(query,max_results)，本地web_fetch共用，不引入MCP和网页界面。

WEB_SEARCH_PROVIDER=mimo|tavily，默认mimo；TAVILY_API_KEY独立且repr隐藏，不能用主LLM密钥替代。TAVILY_SEARCH_DEPTH=basic|advanced默认basic。TAVILY_USD_PER_CREDIT可留空，配置时必须有限正数。开启联网仍使用--web/ENABLE_WEB。

Tavily只发送查询参数，不发送主历史；关闭answer、raw_content和auto_parameters，强制include_usage。固定官方主机和/search路径、Bearer认证、不跟随重定向、不自动重试，不将SDK/HTTP错误正文暴露给模型。每次连接finally关闭，响应有大小限制。公开来源去重、限制标题摘要长度和URL格式，统一SearchResult返回。

账本模型记录沿用schema2。新增schema3 record_type=service、provider=tavily、服务端request_id、reported credits、价格快照与USD估算。缺失或异常usage为未知，不由basic/advanced预期值推算。服务请求不产生本地模型token，不混入token缺失计数；会话和轮次与主请求关联。CNY与USD分开，额度消耗与实际账单扣费区分，历史记录不重算。

离线验证覆盖真实工具循环、配置与凭据隔离、参数、HTTP错误/响应上限/解析、缺失credits、Decimal、未知费用、旧账本、磁盘写失败不影响结果。不读取真实.env、不调用真实服务；提供用户后续真实验收步骤。
