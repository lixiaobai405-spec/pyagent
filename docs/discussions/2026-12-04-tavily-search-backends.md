# Tavily 与网页搜索的两个后端

- **类别**　功能现状
- **状态**　已核实
- **更新日期**　2026-12-04

## 结论

- Tavily 是项目调用的第三方网页搜索服务。本地 `TavilySearchProvider` 使用独立的 `TAVILY_API_KEY` 请求官方 `POST /search`，将搜索结果的标题、链接和内容摘要交回主 Agent，由主模型整理最终回答。项目发送搜索词和必要的搜索参数，关闭 Tavily 的答案生成，并单独记录服务端返回的 credits。
- `web_search` 有两个可选后端。`mimo` 是默认选项，通过独立的 MiMo Chat Completions 请求使用官方联网插件，返回搜索总结和来源。`tavily` 直接请求 Tavily 搜索 API，返回结构化来源。项目启动时按 `WEB_SEARCH_PROVIDER` 选择其中一个，失败时不会自动切换后端，主模型配置独立。
- 联网工具默认关闭，使用 `--web` 或 `ENABLE_WEB=true` 启用。`web_fetch` 由本地程序直接请求指定的公开网页并提取正文，两个搜索后端共用该读取路径。
- 以上行为已对照源码和文档核对。真实 Tavily 搜索及额度对账的状态以 [Tavily 交付记录](../progress/0006-tavily-search.md) 为准。

## 依据

- [项目网页工具说明](../mechanisms/web.md)
- [后端选择和网页读取](../../src/python_agent/mechanisms/web/service.py)
- [Tavily 搜索适配器](../../src/python_agent/mechanisms/web/providers/tavily.py)
- [Tavily Search API 文档](https://docs.tavily.com/documentation/api-reference/endpoint/search)
