# Responses 与终端用量设计

用户已确认实现范围：新增 OpenAI Responses API，项目后续默认使用 Anthropic 学习开发；使用 MiMo v2.6 Flash 国内按量人民币 API；独立用量账本和终端显示查询，暂不做网页。

内部保留 Anthropic 消息块，通过独立 Responses 翻译层实现 input、instructions、工具 call_id、reasoning 回放与输出状态转换。模型请求无服务端会话依赖，使用完整本地历史，store=False，包含可回传加密推理项目。旧 openai 配置含义不变，新增 openai_responses。

用量机制拆分 models、normalization、pricing、store、recorder、service。三种适配器的每次实际 SDK 请求均记录，包括参数重试、输出截断升级和辅助调用；响应解析在记录之后。用途通过 ScopedModel 绑定，会话轮次通过 ContextVar 隔离。队友线程复制创建时上下文，异步工作流沿用 asyncio 的上下文传播。

账本 JSONL 保存请求和归属 ID、UTC 时间、耗时、用途、实际模型、协议、状态、用量、价格快照与预估金额。不保存提示词、模型正文、密钥、工具参数和异常正文。追加和查询共用项目跨进程文件锁；运行数据被 Git 忽略。写账或自动汇总失败不覆盖成功模型结果。

国内 MiMo 实时价格按官方 2026-10-21 表内置，Flash 输入未缓存/缓存/输出每百万分别1.00/0.02/2.00元。未知服务、模型、用量或未支持缓存创建语义不推测金额。Decimal 保存精确费用，历史不随单价更新重算。

终端每轮自动显示已报告计量、费用和未知次数；/usage 支持 turn/session/today/all 与 --details；--usage today|all 在加载模型配置前完成，退出后无需密钥即可查看。today 使用上海时区。

验证包括正式 Session+假SDK工具往返、真实SDK+模拟HTTP格式、拒绝/过滤/截断/失败、缓存与推理子集、未知价格、失败请求、并发与跨进程写入、账本异常不覆盖结果、无凭据查询及启动脚本。真实 API 调用与控制台对账不在本次授权范围内。
