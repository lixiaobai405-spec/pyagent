# MCP（模型上下文协议）工具适配

## 目的

MCP 让 Agent 通过统一协议发现并调用外部工具。宿主为工具分配命名空间、注册服务提供的参数定义，并独立决定权限。当前支持本地文档服务、IBM 天气、Microsoft Learn、高德地图和 Context7。原有 `docs` 和 `deploy` 用于演示进程内模拟工具。

## 按工作区保存常用服务

`/mcp save` 将服务名和可保存的非敏感选项写入当前工作区的 `extensions.json`。`docs_local` 可同时记录工作区内的相对文档目录。`/mcp connect-saved` 根据保存的清单建立本次连接。

| 命令 | 作用 |
| --- | --- |
| `/mcp save docs_local docs` | 为当前工作区保存文档服务及目录 |
| `/mcp save context7` | 为当前工作区保存 Context7 |
| `/mcp list` | 同时查看已保存和当前已连接的服务 |
| `/mcp connect-saved` | 逐项尝试连接已保存服务，并显示每项结果 |
| `/mcp remove-saved context7` | 从工作区的已保存清单中移除 Context7 |

关闭终端会结束服务连接。下次启动时，可重新使用 `/mcp connect-saved`。如果 `docs_local` 当前连接的目录和保存的目录不同，`/mcp connect-saved` 会报告该项冲突。可以先断开当前连接，再按保存清单连接。`/mcp disconnect <服务>` 管理当前连接。凭据由本次启动设置提供。

## 连接本地文档服务

在项目目录安装可选的 MCP 扩展：

```powershell
uv sync --locked --extra mcp --extra dev
```

启动 Agent 后使用以下命令：

| 命令 | 作用 |
| --- | --- |
| `/mcp connect docs_local` | 启动独立进程并搜索当前工作区的 `docs/`。 |
| `/mcp connect docs_local "Project Docs"` | 改用工作区内指定的相对目录。 |
| `/mcp list` | 查看已保存的服务、当前连接、协商的协议版本和已开放工具。 |
| `/mcp disconnect docs_local` | 关闭连接并移除工具。退出 Agent 时也会关闭连接。 |

连接后，可以对 Agent 说「用 `list_docs` 列出文档」，或者「用 `search_docs` 搜索配置项」。

| 工具 | 结果 |
| --- | --- |
| `list_docs()` | 返回当前连接目录及其子目录中的 Markdown 相对路径。它只列文件名，达到扫描或输出上限时返回 `truncated: true`。 |
| `search_docs(query, limit=5)` | 搜索 UTF-8 Markdown 内容，返回相对路径、行号和片段，最多 10 条。 |

Agent 使用带服务名前缀的 `mcp__docs_local__list_docs` 和 `mcp__docs_local__search_docs`。仅连接允许交给当前模型处理的文档目录。

终端追踪记录手动连接、断开和工具调用的状态与耗时。`/trace --failed` 可以筛选超时或失败。工具调用等待约 5 秒后超时，随后关闭并回收服务子进程，撤下该服务的工具。服务自行退出时，Agent 也会在下一次显示状态或请求模型前撤下工具。Agent 仍可继续工作，重新使用文档工具时手动连接。子进程接收 SDK 的常规系统环境变量，模型密钥和项目的 `.env` 不传入。

## 连接 IBM 天气和 Microsoft Learn

在项目目录安装锁定依赖，再启动 Agent。只用 Microsoft Learn 时，安装上一节的 `mcp` 扩展即可。

```powershell
uv sync --locked --extra mcp-weather --extra dev
.\.venv\Scripts\python.exe -m python_agent
```

启动后在 Agent 提示符中输入以下命令。

```text
/mcp connect ibm_weather
/mcp connect microsoft_learn
/mcp list
```

| 服务 | 传输 | 可用工具 |
| --- | --- | --- |
| `ibm_weather` | 项目虚拟环境中的 `chuk-mcp-open-meteo` 子进程，通过 stdio 连接。天气数据来自 Open-Meteo。 | `geocode_location`、`get_weather_forecast`、`get_air_quality`、`get_historical_weather`、`get_marine_forecast`、`interpret_weather_code` |
| `microsoft_learn` | 官方无须认证的 Streamable HTTP（流式 HTTP）端点。 | `microsoft_docs_search`、`microsoft_docs_fetch`、`microsoft_code_sample_search` |

可对 Agent 说「用 IBM 天气查杭州现在多少度」或「用 Microsoft Learn 查 Azure Functions 的 Python 定时触发器，并引用官方链接」。天气查询通常先把地名转换为经纬度，再查询预报。微软文档工作流可先搜索，再按返回的链接读取正文。

工具以 `mcp__<服务名>__<工具名>` 注册，权限由宿主白名单控制。连接时会查询当前工具定义。Microsoft Learn 报告工具变更或拒绝调用后，宿主会在下一次构建模型请求或查询连接状态时重新发现工具。原调用的错误仍交给 Agent 处理。

外部工具调用的默认等待时间为 18 秒，超时后关闭对应连接并撤下该服务的工具。单次工具结果最多返回 24,000 个字符，长搜索结果优先保留完整的前几项，并标记裁剪。使用 `/trace` 查看调用状态和耗时，用 `/trace --failed` 筛选失败。可以用 `/mcp disconnect ibm_weather` 和 `/mcp disconnect microsoft_learn` 单独断开，退出会话时自动关闭。

两项服务都无需填写密钥。天气功能使用 [Open-Meteo 的非商业免费服务](https://open-meteo.com/en/pricing)。微软服务接收发送给工具的查询或文档地址。服务详情见 [IBM 天气项目](https://github.com/IBM/chuk-mcp-open-meteo) 和 [Microsoft Learn MCP](https://github.com/MicrosoftDocs/mcp)。

## 连接高德地图和 Context7

使用已有的 `mcp` 扩展即可。两个服务均连接官方的 Streamable HTTP 端点。把所需变量填入启动时使用的本地 `.env`（或当前进程环境），然后启动或重启 Agent。进程环境中的同名变量优先。

```dotenv
AMAP_MAPS_API_KEY=
CONTEXT7_API_KEY=
```

- **高德地图**需要高德开放平台的 **Web 服务 Key**。个人认证开发者在个人学习研究范围内可享基础服务免费月配额。调用之前在高德控制台确认还剩的免费额度，超额可能消耗流量包或余额。宿主开放地点、地理编码、距离、路线和天气等查询工具。[创建 Key](https://lbs.amap.com/api/mcp-server/create-project-and-key) · [MCP 接入](https://lbs.amap.com/api/mcp-server/gettingstarted) · [免费条件](https://lbs.amap.com/faq/advisory/authorization/43168) · [计费说明](https://lbs.amap.com/pages/base_service_price)
- **Context7** 可留空密钥匿名查询。使用免费账户的 Key 后，MCP、CLI 和 API 共用每月 1,000 次基础额度。宿主开放 `resolve-library-id` 和 `query-docs`，分别用于匹配库和查询文档。[连接与限流说明](https://context7.com/docs/resources/troubleshooting) · [免费额度](https://context7.com/docs/plans-pricing)

进入交互会话后使用以下命令。可按需单独连接一个服务。

```text
/mcp connect context7
/mcp connect amap_maps
/mcp list
/mcp disconnect amap_maps
/mcp disconnect context7
```

连接后，可以问「用高德查询杭州西湖景区的位置」或「用 Context7 查 Python Click 如何定义布尔选项」。命令只接受内置服务名。密钥按服务分别发送，高德使用 URL 查询参数，Context7 使用 Bearer 请求头。连接命令本身只握手并发现工具。Agent 使用这些工具的后续对话仍按主模型的计费方式处理。

## 实际入口

[`mcp/adapter.py`](../../src/python_agent/mechanisms/mcp/adapter.py) 负责注册和权限，[`mcp/sdk.py`](../../src/python_agent/mechanisms/mcp/sdk.py) 在后台事件循环中维护 SDK 连接。[`mcp/stdio.py`](../../src/python_agent/mechanisms/mcp/stdio.py) 接入本地子进程，[`mcp/http.py`](../../src/python_agent/mechanisms/mcp/http.py) 接入远程 HTTP 服务。[`mcp/client.py`](../../src/python_agent/mechanisms/mcp/client.py) 与 [`mcp/mock_servers.py`](../../src/python_agent/mechanisms/mcp/mock_servers.py) 提供模拟工具示例。

## 数据流

真实链路由 `/mcp connect` 启动。SDK 通过相应传输协商版本并调用 `tools/list`。宿主把发现的只读工具接入 `ToolExecutor` 和 `PermissionPolicy`。模型可见的 `connect_mcp` 用于原有模拟服务。

## Python 学习点

`bind_handler(client, tool_name)` 工厂函数为每个工具创建独立闭包，固定服务端和工具路由，避免循环变量晚绑定，也避免模型参数覆盖固定路由。返回的 handler 只接收工具业务参数。批量注册前先完整校验，降低部分注册风险。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.mcp
.\.venv\Scripts\python.exe -m examples.mcp_local
.\.venv\Scripts\python.exe -m examples.mcp_external
```

[`mcp.py`](../../examples/mcp.py) 演示进程内模拟工具。[`mcp_local.py`](../../examples/mcp_local.py) 使用真实子进程和临时文档。[`mcp_external.py`](../../examples/mcp_external.py) 默认离线解释天气代码，可加 `--live` 查询真实杭州天气和 Microsoft Learn 文档，也可用 `--live-context7` 匿名查询 Click 文档。`--live-amap` 从当前进程环境读取 `AMAP_MAPS_API_KEY` 并发起一次地理编码查询，会使用高德额度。示例通过模拟模型驱动工具调用，没有主模型费用。

## 边界

`docs_local` 的目录边界由宿主和搜索服务共同校验，跳过隐藏项、符号链接、目录连接、具有多个硬链接的文件和常见敏感文件名。外部服务使用内置的启动模块或固定 HTTPS 端点。IBM 天气开放单地点查询，批量查询未加入宿主白名单。
