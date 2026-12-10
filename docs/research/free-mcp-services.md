# 免费 MCP 服务选型

核对日期：2026-11-22。范围包括个人学习、开发、科研检索、公共数据和办公。依据是服务商、数据方或代码维护者发布的文档。这里的接入状态基于文档，尚未经本项目实时连接验证。

## 从这几个开始

| 使用场景 | 候选 | 为什么值得试 |
| --- | --- | --- |
| 日常开发查第三方库文档 | **Context7** | 补充现有 Microsoft Learn 的覆盖范围。匿名可轻量试用，免费账户有明确月额度。 |
| 科研课程找预印本 | **arXiv MCP** | 可在本地运行 Python 子进程，按论文编号读取、整理引用。适合练习接入一个真实的 stdio 服务。 |
| 查询可引用的公共数据 | **NASA Earthdata** 或 **USAFacts** | 都有公开的 Streamable HTTP 端点。前者查全球地球科学数据，后者查美国公共统计。 |
| 国内地点与出行 | **高德地图 MCP** | 官方支持地址、地点和路线查询，个人学习可用符合条件的免费配额，需要申请 Key 并注意计费设置。 |
| 课设报告出图 | **AntV Chart** | 开源的图表工具。默认云渲染免费，公开样例可直接使用这项能力，私有数据可考虑自部署渲染。 |

## 项目已接入的服务

| 名称 | 传输与费用边界 | 来源 |
| --- | --- | --- |
| `docs_local` | 本项目自带的 stdio 服务，在本地搜索指定目录的 Markdown。无需第三方账户，无外部文档服务费用。 | [项目 MCP 指南](../mechanisms/mcp.md) |
| `ibm_weather` | IBM 维护的开源 stdio 包，运行在本地，天气请求发往 Open-Meteo。公开 API 无需 Key，免费服务限非商业用途。官网列出每日 10,000 次、每小时 5,000 次、每分钟 600 次的上限。商业服务另有订阅。 | [IBM 源码](https://github.com/IBM/chuk-mcp-open-meteo) · [Open-Meteo 定价](https://open-meteo.com/en/pricing) |
| `microsoft_learn` | 微软官方 Streamable HTTP 端点 `https://learn.microsoft.com/api/mcp`，无需认证，可搜索和读取官方产品文档及代码示例。 | [Microsoft Learn MCP](https://github.com/MicrosoftDocs/mcp) |

## 日常查询与学习

| 服务 | 能做什么 | 接入与免费范围 |
| --- | --- | --- |
| **Time** | 查询 IANA 时区的当前时间，转换会议时间。 | 本地 stdio，MCP 官方参考实现，MIT 许可，安装完成后可离线使用，无需账户。 [Time 源码与文档](https://github.com/modelcontextprotocol/servers/blob/main/src/time/README.md) |
| **Wikipedia MCP** | 搜索和读取维基百科正文，支持指定语言。 | `progamesigner/wikipedia-mcp` 是 MIT 许可的社区实现，支持本地 stdio，运行时访问 Wikimedia API。公开 API 请求受使用政策和速率限制约束，需使用合规的 User-Agent。 [服务器源码](https://github.com/progamesigner/wikipedia-mcp) · [Wikimedia API 访问政策](https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy) · [速率限制](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits) |
| **Wikidata MCP** | 查询结构化实体、属性和公开事实，适合按人物、地点或作品关系做查询。 | Wikimedia Deutschland 仓库公布 `https://wd-mcp.wmcloud.org/mcp`，快速说明直接给出公开端点，未列账号要求、定价或服务等级协议（SLA）。可按 BSD-3-Clause 许可自部署。 [服务文档](https://wd-mcp.wmcloud.org/) · [维护方源码](https://github.com/wmde/WikidataMCP) |
| **Wikimedia Enterprise Docs** | 搜索 Wikimedia Enterprise 的指南与 API 规范。它提供的是 Enterprise 文档内容，查维基百科正文可用上面的 Wikipedia MCP。 | 官方 Streamable HTTP `https://enterprise.wikimedia.com/mcp`，公开、只读、无需凭据。Enterprise 数据 API 另有开户和套餐。 [Wikimedia Enterprise MCP 文档](https://enterprise.wikimedia.com/docs/agents/) |
| **高德地图 MCP** | 中国境内常用地点搜索、地理编码、交通路线规划。 | 官方 Streamable HTTP `https://mcp.amap.com/mcp`，需要开放平台申请的 Web 服务 Key，按官方文档在 URL 查询参数传递。个人认证开发者以个人研究学习为目的时，基础服务可按月享受免费配额，额度按服务组计算。超额可依次消耗已购流量包和账户余额。 [MCP 接入](https://lbs.amap.com/api/mcp-server/gettingstarted) · [个人及商业授权](https://lbs.amap.com/faq/advisory/authorization/43168) · [基础服务计费](https://lbs.amap.com/pages/base_service_price) |

## 科研与文献

| 服务 | 能做什么 | 接入与免费范围 |
| --- | --- | --- |
| **arXiv MCP** | 读预印本的 LaTeX 小节、导出 BibTeX、查看引用或可选搜索。适合课题阅读与引用整理。 | `blazickjp/arxiv-mcp-server` 是 Apache-2.0 许可的社区实现，默认本地 stdio。基本 arXiv 读取无需第三方 Key，可选能力另外访问各自数据源。arXiv 旧 API 限单连接、每三秒至多一次请求，论文再发布按各论文许可。 [服务器源码](https://github.com/blazickjp/arxiv-mcp-server) · [arXiv API 条款](https://info.arxiv.org/help/api/tou.html) |
| **PubMed / Europe PMC 社区 MCP** | 搜索论文、摘要和引用，获取公开可用的全文。 | `cyanheads/pubmed-mcp-server` 使用 Apache-2.0 许可，有本地 stdio、Streamable HTTP 和维护者公布的公开端点 `https://pubmed.caseyjhand.com/mcp`。公开端点的长期配额与可用性待核验。对 NCBI 上游，无 Key 默认每秒 3 次，免费账户生成的 Key 通常提升至每秒 10 次。全文访问取决于来源与许可。 [服务器源码](https://github.com/cyanheads/pubmed-mcp-server) · [NCBI E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25497/) · [EMBL-EBI 的 Europe PMC 服务说明](https://www.ebi.ac.uk/training/online/courses/embl-ebi-programmatically/europe-pmc-programmatically/) |
| **Anthropic PubMed Connector** | 搜索 PubMed 引文、读摘要及 PMC 可用全文。 | Anthropic 在 Claude 连接器目录公布 `https://pubmed.mcp.claude.com/mcp` 并标明无需登录。该说明面向 Claude 客户端，独立 Python 客户端和配额待核验。 [Anthropic 连接器页面](https://claude.com/marketplace/connectors/pubmed) |
| **OpenAlex** | 跨学科查询论文、作者、机构、期刊及引用信息。 | 官方 Streamable HTTP `https://mcp.openalex.org/mcp`，通过 OAuth（授权协议）登录免费 OpenAlex 账户，查询计入账户 API 的每日免费预算。研究查询工具可与作者个人资料维护工具分别授权。 [OpenAlex 连接器文档](https://help.openalex.org/access/connector/) |
| **Open Targets Platform MCP** | 查询公开的疾病及药物研究证据。 | 平台官方实验服务公布 `https://mcp.platform.opentargets.org/mcp`，连接说明未要求凭据，文档将上游平台描述为免费资源。远程配额和 SLA 待核验。Apache-2.0 源码支持本地 stdio 或 HTTP。 [官方文档](https://platform-docs.opentargets.org/data-access/model-context-protocol) · [平台源码与接入](https://github.com/opentargets/platform-mcp) · [EMBL-EBI 平台说明](https://www.ebi.ac.uk/training/online/courses/embl-ebi-programmatically/open-targets-programmatically/) |

## 公共数据

| 服务 | 能做什么 | 接入与免费范围 |
| --- | --- | --- |
| **NASA Earthdata MCP** | 搜索地球科学数据集和具体数据文件，按地区、时间、卫星任务等筛选，获取访问方式。 | 官方 Streamable HTTP `https://cmr.earthdata.nasa.gov/mcp/v1`，数据发现无需认证。Harmony 转换工具和实际数据文件下载需 Earthdata Login。NASA 建议复杂查询采用 60 秒超时，高于本项目外部 MCP 的默认 18 秒。 [NASA 用户指南](https://nasa.github.io/earthdata-mcp/consumers/earthdata-mcp-server-user-guide/) · [NASA 源码与超时说明](https://github.com/nasa/earthdata-mcp) |
| **USAFacts Data MCP** | 查美国政府公开统计的时间序列和来源，适合做人口、经济或教育数据示例。 | USAFacts 托管的公开测试版，Streamable HTTP `https://data.mcp.usafacts.org/mcp`，明确免费且无需 API Key，无 SLA。 [USAFacts 接入文档](https://usafacts.org/mcp/) |
| **FRED MCP** | 查通胀、利率、失业率等经济时间序列，读取指标元数据并生成图表或 CSV、JSON 下载链接。 | 圣路易斯联储官方远程服务 `https://mcp.stlouisfed.org`，免费，需要经 Okta 注册独立的 FRED MCP Connector 账户，无需 FRED API Key。 [FRED 官方指南](https://fred.stlouisfed.org/help/data/connecting-fred-to-ai-services/fred-mcp-connector) |
| **data.gouv.fr MCP** | 搜索法国政府开放数据目录，查看数据集与数据文件信息。 | 法国开放数据平台公开托管的 Streamable HTTP `https://mcp.data.gouv.fr/mcp`，无需认证。可按 MIT 许可本地部署。数据再使用须检查具体数据集许可。 [平台源码与官方接入说明](https://github.com/datagouv/datagouv-mcp) |
| **World Bank Data360** | 搜索各国的经济、贫困、人口与发展指标，读取指标元数据及时间序列。 | 世界银行公开提供 Streamable HTTP `https://maimcpext.worldbank.org/ext/data360/mcp` 的免凭据配置示例，部分机构托管环境另需授权。可按 MIT 与 World Bank IGO Rider 自托管。为查询补充指标说明时，可加载官方建议的 MCP 资源。 [世界银行接入文档](https://worldbank.github.io/data360-mcp/) · [源码与许可](https://github.com/worldbank/data360-mcp) |
| **GovInfo MCP** | 检索美国政府印刷局的官方联邦出版物和元数据。 | 官方公开预览端点 `https://api.govinfo.gov/mcp`，需要 GovInfo API Key，可复用已有的 api.data.gov Key。适合作为需要 Key 的公共数据服务练习。 [GovInfo 预览公告](https://www.govinfo.gov/features/mcp-public-preview) · [接入指南](https://github.com/usgpo/api/blob/main/docs/mcp.md) |

## 开发与办公

| 服务 | 能做什么 | 接入与免费范围 |
| --- | --- | --- |
| **Context7** | 查询 Python、JavaScript 等第三方开源库的文档与示例。 | Upstash 官方 Streamable HTTP `https://mcp.context7.com/mcp` 支持低限额匿名使用，注册免费账户并使用 Key 后，MCP、CLI 和 API 合计每月 1,000 次。用尽后每日至多 20 次补充调用，免费账户达到上限会被限制。也有 MIT 许可的本地 stdio 包，文档检索仍走 Context7 后端。 [接入与限流说明](https://context7.com/docs/resources/troubleshooting) · [官方套餐](https://github.com/upstash/context7/blob/master/docs/plans-pricing.mdx) · [源码](https://github.com/upstash/context7) |
| **Fetch** | 把网页内容提取为模型可读的文本。 | MCP 官方参考服务，本地 stdio、MIT，无账户。访问目标网站仍受其权限和速率规则约束。上游明确提示此服务可访问本地或内网地址。本项目已有校验公网地址和重定向的 `web_fetch`，处理任意 URL 时优先沿用现有边界。 [Fetch 文档](https://github.com/modelcontextprotocol/servers/blob/main/src/fetch/README.md) · [项目网页工具说明](../mechanisms/web.md) |
| **GitHub MCP** | 查代码仓库、议题、合并请求及其状态。 | GitHub 官方 MIT 实现，可用本地 stdio，远程端点 `https://api.githubcopilot.com/mcp/`。需 OAuth 或个人访问令牌（PAT），访问范围与额度受账号、令牌和 GitHub API 规则约束。用于查资料时，可启用只读模式并限制工具集。 [GitHub 官方服务](https://github.com/github/github-mcp-server) · [GitHub REST 限流](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) |
| **Playwright MCP** | 在浏览器里打开页面、检查页面及复核交互，适合本地项目的前端验收。 | Microsoft 官方 Apache-2.0 项目，本地 stdio 默认无需服务账号，也支持自托管 HTTP。运行需 Node.js 和浏览器，网站自身的登录和计费仍适用。 [Microsoft 源码与接入](https://github.com/microsoft/playwright-mcp) |
| **Tavily MCP** | 搜索网页、提取正文或做站点分析。 | 官方远程 HTTP `https://mcp.tavily.com/mcp/`，登录后走账户配额，免费账户每月 1,000 credits（服务积分），无需信用卡。也提供仅 Search 和 Extract 的无 Key 模式，需按文档配置请求头。项目已集成 Tavily REST 搜索，只有需要新增工具时才有额外接入价值。 [Tavily MCP 文档](https://docs.tavily.com/documentation/mcp) · [Credits 与定价](https://docs.tavily.com/documentation/api-credits) |
| **AntV MCP Server Chart** | 从表格数据生成趋势图、柱状图等，适合报告和演示。 | AntV 官方开源包，默认 stdio 也支持 Streamable HTTP。默认发图表参数给 AntV 的云端免费渲染，未公开额度。可用 `VIS_REQUEST_SERVER` 指定私有渲染服务，已有的三种地图图表不支持该私有方案。 [AntV 源码](https://github.com/antvis/mcp-server-chart/blob/main/README.md) |
| **DuckDB / MotherDuck Local MCP** | 对本地 DuckDB 数据文件跑 SQL 并查询表结构。 | 维护方的 MIT 软件，可用本地 stdio，查询本地数据库无需 MotherDuck 账户或云用量。远程 MotherDuck 模式另需令牌。只读数据库连接之外，还应限制进程可以访问的数据文件。 [MotherDuck 源码与部署边界](https://github.com/motherduckdb/mcp-server-motherduck) |
| **Notion MCP** | 搜索工作区、读取页面、更新页面和数据库。 | Notion 官方远程服务 `https://mcp.notion.com/mcp` 通过 OAuth 授权。官方明确日常读写操作不耗积分，仍适用常规限流。工具范围取决于工作区权限和功能档位，免费工作区可用工具范围待验证。 [Notion MCP](https://developers.notion.com/guides/mcp/overview) · [Notion 积分说明](https://www.notion.com/help/standard-select-and-notion-credits-eligible-features) · [Notion 套餐](https://www.notion.com/pricing) |

## 在本项目中如何判断可接入

- 项目当前实现了 stdio（标准输入输出）和 Streamable HTTP（流式 HTTP），真实服务通过内置名称连接。表里的端点和包是后续接入候选。实现时要增加服务注册和工具权限，按服务能力验证协议、认证与返回格式。 [现有 MCP 指南](../mechanisms/mcp.md) · [命令入口](../../src/python_agent/commands.py)
- 适合第一轮验证的是一个本地 stdio 服务和一个匿名远程服务。例如用 Time 查两个时区，再用 NASA Earthdata 查询指定地区的公开数据集。首轮验证应记录协商版本、实际工具名、一个最小调用的输出和来源，以及当前网络环境的可用性。
- 免费 MCP 服务、上游数据服务和模型用量是不同账项。例如本地 MCP 包没有使用费，仍可能调用有额度的 API，而工具结果发给模型后也会占用模型上下文。需要持久使用时，以提供方当前条款及账户控制台为准。
