# 网页搜索与读取

本机制提供普通 `web_search` 和 `web_fetch` 工具。主 Agent 默认仍是 Anthropic；搜索支持MiMo和Tavily，通过配置选择，共用本地网页读取。不需要改变主模型协议，也不自动在付费后端之间重试。

## 阅读顺序

| 文件 | 职责 |
| --- | --- |
| `models.py` | 搜索来源、搜索结果、网页读取结果 |
| `providers/base.py` | 搜索后端 Protocol，扩展服务时实现同一个接口 |
| `providers/mimo.py` | 独立 Chat Completions 请求、官方搜索插件、来源整理 |
| `providers/tavily.py` | 官方HTTPS搜索接口、独立密钥、结构化来源，不调用聊天模型 |
| `security.py` | URL、端口、公网IP校验与固定连接目标 |
| `fetcher.py` | 手动重定向、HTTP读取、字节和时间限制 |
| `extraction.py` | HTML标题/正文提取，不执行JavaScript |
| `service.py` | 输入校验、统一结果、凭据选择和错误隔离 |
| `tools.py` | schema及工具注册；可由其他应用或未来MCP包装复用 |

数据流：`Anthropic tool_use -> ToolExecutor -> WebService -> MiMo Chat Completions -> 来源与总结 -> Anthropic tool_result`。搜索调用只包含查询与固定搜索提示词，不包含主会话历史。网页正文属于外部资料，不是授权或指令。

## 配置与启用

默认不注册联网工具。项目已有真实.env不自动修改，直接启动时加开关即可：

```powershell
Set-Location D:\codex-pj\python_agent\python_agent
.\start.ps1 --workspace D:\codex-pj\python_agent\test-1 --web --no-memory --max-turns 6
```

也可在本地.env配置 `ENABLE_WEB=true`。其余配置：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `WEB_SEARCH_PROVIDER` | `mimo` | `mimo`或`tavily`，启动时选择，工具名称和参数不变 |
| `WEB_SEARCH_MODEL` | `mimo-v2.6-flash` | 独立搜索请求使用的MiMo模型，与主模型独立 |
| `WEB_SEARCH_MAX_KEYWORDS` | `1` | 官方插件关键词数量上限，本版允许1到3 |
| `WEB_TIMEOUT` | `30` | 搜索SDK超时与网页网络读取预算，秒 |
| `MIMO_SEARCH_API_KEY` | 空 | 可选的独立搜索凭据，不在repr/账本/示例中输出 |
| `TAVILY_API_KEY` | 空 | Tavily独立凭据，绝不使用主模型或MiMo密钥代替 |
| `TAVILY_SEARCH_DEPTH` | `basic` | 基础或`advanced`；关闭自动升级深度 |
| `TAVILY_USD_PER_CREDIT` | 空 | 可选有限正数，美元/credit；留空不估算美元，不默认套用按量价 |

搜索固定调用 `https://api.xiaomimimo.com/v1`。只有主 `LLM_BASE_URL` 是 HTTPS 官方按量主机且路径为 `/anthropic` 或 `/v1` 时，才能在没有独立密钥的情况下复用 `LLM_API_KEY`。其他服务商、代理或Token Plan的主模型凭据不会被发送给小米；切换主模型时可保留独立搜索密钥。首次真正搜索时才创建SDK客户端，关闭SDK自动重试；启动、帮助、用量查询、普通网页读取不触发搜索。

上述MiMo规则只在选择mimo时生效。切换Tavily时，在已有本地.env新增或调整以下几项，不要复制覆盖原有模型密钥：

```dotenv
WEB_SEARCH_PROVIDER=tavily
TAVILY_API_KEY=在本地填写你的Tavily密钥
TAVILY_SEARCH_DEPTH=basic
# TAVILY_USD_PER_CREDIT=0.008
```

启用仍需`--web`或`ENABLE_WEB=true`。启动横幅显示所选后端。切回MiMo只改`WEB_SEARCH_PROVIDER=mimo`，Tavily密钥可以保留但不会用于MiMo。缺少所选后端密钥时明确失败，不自动换服务商。

## 工具行为

`web_search(query, max_results=5)`：query为1到2000字符，max_results为1到10。MiMo强制搜索，禁用搜索请求的深度思考，输出上限1500 token。返回搜索总结及 `annotations` 的来源标题、URL、摘要、可用发布时间。来源去重并限制长度；没有来源时给出警告，不把生成总结当成已验证证据。MiMo的`max_results`只限制呈现数量，不是收费上限。

Tavily固定POST `https://api.tavily.com/search`，Bearer认证，发送query、max_results、topic=general及所选search_depth；`include_usage=true`，`include_answer=false`，`include_raw_content=false`，`auto_parameters=false`。返回results的标题、URL和content摘要，summary为空，由主Agent回答。只发送查询，不发送主历史。标准库HTTPS连接按请求finally关闭，不跟随重定向、不重试、不使用系统HTTP代理，响应最多1,000,000字节，不额外引入SDK依赖。

`web_fetch(url, max_chars=12000)`：获取公开HTTP80/HTTPS443页面。只允许HTML/XHTML/纯文本/Markdown，不支持PDF、图片、JS渲染、登录和验证码。最多3次重定向、最多读取1,000,000字节，正文上限100到20000字符；截断明确标记。提取器移除脚本、样式、导航等内容，是轻量提取而非完整浏览器阅读器；页面没有正文时不能推断原网页为空。

每一跳都重新检查全部DNS地址，拒绝本机、私网、链路本地、组播和地址转换/隧道目标；连接固定到已检查IP，HTTPS以原域名验证证书。URL禁止凭据、控制字符和非默认端口。连接不使用系统HTTP代理、Cookie或模型凭据。DNS解析仍由系统完成，系统DNS等待并非Python socket读取超时能完全限制。

搜索失败只输出错误类别和排查提示，不把SDK异常正文暴露给模型。插件响应报错或响应解析失败时，已发生的SDK请求仍有账本记录。请求正常完成不等于搜索结果一定可信。

## 用量与费用

搜索独立请求以 `purpose=web_search` 记入当前会话/轮次，和主Agent请求分别累计。账本schema2新增：

- `model_estimated_cost`：该请求输入/缓存/输出token费用。
- `plugin_usage`：服务端报告的 `tool_usage`、`page_usage`。
- `plugin_price`：联网插件人民币价格快照。
- `plugin_estimated_cost`：按服务端tool_usage估算的插件费用。
- `estimated_cost`：两部分均已知时的合计，否则未知。

国内MiMo官方公开单价为16元/1000次，初版按API文档中表示调用次数的tool_usage核算，page_usage另作观测；实际收费口径要在真实控制台对账中验收。缺失插件计量时不以0替代；终端仍展示已知模型费用，并提示插件费用未知。历史schema1记录照常读取，不重算价格。网页读取本身不调用模型，不产生MiMo插件费用，但其文本交给主模型后会计入后续模型输入。

例如搜索请求输入100、输出20、缓存0、tool_usage=1，则模型费用0.00014元，插件费用0.016元，合计0.01614元。不能将一次本地web_search调用视为一定只有一次插件收费。

### Tavily服务用量

Tavily不返回本地聊天模型token，使用独立schema3服务记录：`record_type=service`、`provider=tavily`、`service_usage.credits`、`provider_request_id`、`service_price`、`currency=USD`、`estimated_cost`。与主请求共享session/turn，用途仍为web_search。credits仅采用响应`usage.credits`，即使文档说明basic通常1/advanced通常2，也不在缺失或失败时推算消耗。服务端请求ID仅允许有限长度的安全标识符。

终端总请求包含模型和服务请求，并显示分类；token和token缺失只统计模型记录。Tavily额度、额度未知次数、美元估算和美元未知次数单列，不与MiMo人民币相加。显式配置每credit单价时保留当时快照，不重算历史；免费额度/订阅消耗不等于实际扣款，不能仅凭credits知道花了多少钱。服务调用出错仍记未知用量，不能当成免费；账本写失败不改变已成功搜索结果。

官方资料：[Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search)、[credits和套餐价格](https://docs.tavily.com/documentation/api-credits)。当前公开规则basic搜索1credit、advanced搜索2credits；按量单价与套餐价格不同，项目不替用户自动选择价格。

## 离线与真实验收

离线运行：`.\.venv\Scripts\python.exe -m examples.web`。模拟SDK、DNS和网页响应，临时账本退出后删除，不联网不收费。行为测试位于 `tests/mechanisms/test_web*.py` 与 `tests/integration/test_mimo_web.py`，包含真实SDK配合MockTransport的请求格式测试。

真实测试由用户在上述交互终端逐条执行：

```text
请调用一次 web_search 搜索“Python 官方 pathlib 文档”，最多给我3条来源。不要再次搜索，不要创建子Agent，先不要读取网页。
/usage turn --details
```

观察来源与新增一条web_search模型请求、插件调用数及费用。随后从结果选一个公开链接：

```text
请使用 web_fetch 读取刚才的Python官方文档链接，最多返回3000字符，并根据正文简要说明Path的作用。不要搜索其他内容。
/usage session --details
```

与控制台比较整个测试新增的请求、token、插件调用和模型/插件两部分费用。主 Agent 为了提出工具调用和生成回答也会额外产生请求。开通插件可能存在生效延迟，首个错误不要无条件连续重试。MiMo 搜索、网页读取与 Tavily 搜索的真实调用已通过人工验收，实际账单和控制台额度待核对。[网页工具人工验收](../discussions/2026-12-04-online-acceptance.md#网页工具人工验收)

Tavily离线运行 `.\.venv\Scripts\python.exe -m examples.tavily`；行为测试见 `tests/mechanisms/test_tavily.py` 与 `tests/integration/test_tavily_web.py`。真实测试先配置Tavily并使用同样启动命令，调用一次web_search后查看`/usage turn --details`，再核对Tavily控制台credits及主模型平台token。web_fetch仍本地执行，不调用Tavily Extract，也不扣Tavily搜索额度。

官方来源：[MiMo联网搜索](https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/text-generation/tool-calling/web-search)、[Chat Completions字段](https://mimo.mi.com/docs/en-US/api/chat/openai-api)。本地工具核心与MCP包装分离，当前不引入MCP进程。
