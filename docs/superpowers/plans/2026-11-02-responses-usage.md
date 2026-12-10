# Responses 与终端用量账本执行计划

**Goal:** 新增 Responses 适配，保持 Anthropic 默认，支持 MiMo 按量费用与终端离线查询。

**Architecture:** 内部仍以 Anthropic 内容块组织循环；Responses 翻译独立于主循环。每次 SDK 请求经 recorder 记录元数据和原始 usage 的规范化结果，不保存提示词、响应正文、密钥或异常正文。价格按服务地址和模型匹配，保存当时单价快照；JSONL 账本使用项目文件锁。

**Tech Stack:** Python、现有 openai/anthropic SDK、Decimal、JSONL、pytest，无新依赖。

用户已确认范围与直接执行；在当前分支保留已有改动，不提交、不做真实 API 请求。

- [x] Task 1：新增 `llm/responses.py` 与 `llm/responses_translate.py`，配置 `openai_responses`；测试文本、拒绝、工具往返、reasoning 回放、截断和失败状态。
- [x] Task 2：新增 `mechanisms/usage/{models,normalization,pricing,store,recorder,service}.py`；测试缓存语义、Decimal 计费、未知用量/价格、失败请求、持久化和并发。
- [x] Task 3：在三个适配器的实际 SDK 调用边界接入记录；bootstrap 为各机制绑定用途，session 绑定轮次；新增 `/usage` 和无凭据 `--usage` 查询与自动轮次汇总。
- [x] Task 4：更新默认 MiMo Anthropic 示例配置、README、中文机制文档与离线示例，保持启动脚本；运行全套 pytest、compileall、启动帮助和用量查询验收。

验收重点：缓存命中不可重复计入输入；推理 token 不重复加价；Anthropic input_tokens 不含 cache_read/cache_creation，规范化时相加；缺失用量不能算零费用；陌生服务不可套用小米价格；异常和解析失败仍入账；辅助模型调用不能漏记。
