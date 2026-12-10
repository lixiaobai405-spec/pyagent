# 模型清单与终端切换

`pyagent --model <简称>` 和 `/model` 先加载 pyagent 源码目录的 `model/<厂商>/models.toml`，再加载 Agent Home（用户数据目录）的 `models.toml`。各工作区共享厂商清单。普通启动沿用原有 `.env` 行为。`--env-file` 可为命名模型提供超时、记忆和联网等通用设置。[厂商配置目录](../../model/README.md)

## 共享连接配置

同一厂商的模型通过 `provider` 引用 `[providers.<厂商>]` 的协议、端点、凭据来源和代理。Agent Home 中同名的厂商表按字段覆盖，同名的模型条目整条替换。可以在本机清单里只填写需要覆盖的 `proxy_url`。本机路径为 `D:\.pyagent\models.toml`，下面的地址是示例。

```toml
[providers.openai]
proxy_url = "http://127.0.0.1:7890"
```

原有完整条目可以和共享写法共存。完整条目在 `[models.<简称>]` 内提供整套连接字段。共享条目只引用一个服务商连接。部分填写连接字段时，清单提示补齐或使用共享写法。`fallback_model` 和 `evaluator_model` 继续按单个模型配置。

厂商清单用 `credential = { file = ".env", env = "OPENAI_API_KEY" }` 这样的引用从同目录的 `.env` 读取密钥。相对路径以声明 `credential` 的 `models.toml` 所在目录为基准。`credential` 也支持绝对路径，或省略 `file` 以读取进程环境中的变量。MiMo 的 Anthropic 兼容配置可用 `credential.kind = "auth_token"` 指定令牌认证。

已有本机凭据引用继续生效。例如 Agent Home 的 MiMo 条目可以引用项目 `.env` 中的 `LLM_API_KEY`。迁移到 `model/mimo/.env` 时，先填好新文件，再移除 Agent Home 对 `credential` 的覆盖。客户端使用选中条目解析出的认证信息。

```powershell
pyagent --model openai-sol-62
pyagent --model deepseek-flash
```

选中模型的连接中有有效的 `proxy_url` 时，软件开发工具包（SDK）为它单独配置 HTTP 或 HTTPS 代理。省略该字段时直连模型端点。两种连接方式均忽略 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 和 `NO_PROXY`。本机修改代理后可重新选择当前模型，应用新连接配置。命名模型开启 MiMo 搜索时，如果主服务端点无法复用 MiMo 密钥，请单独提供 `MIMO_SEARCH_API_KEY`。

## 切换与续接

- `/model` 按 OpenAI、MiMo 和 DeepSeek 分组，显示简称、模型 ID 和「代理」或「直连」。输入编号选模型，回车返回。也可以用 `/model use deepseek-flash` 直接选模型。清单标注无效条目，选择时才读取对应凭据。确认前复查选中模型的身份及连接方式。
- 选定模型后，可按 `1-3,6` 这样的编号选择问答。回车跳过问答选择，再选择是否带入当前补充说明和启用工作区记忆。同一工作区的会话级排除随切换带入，预览会展示这些排除项。最终输入 `y` 确认切换，回车取消。[会话上下文命令](context.md#终端中的会话上下文)
- 切换成功后终端显示新会话 ID。即使立刻退出，也可在工作区运行 `pyagent --sessions continue`，或用 `pyagent --sessions open <会话ID>` 精确打开。已保存的原会话可以继续用原模型打开。
- 续接会重新读取清单和身份匹配的连接设置。若简称已变，可以通过唯一匹配的模型身份续接。多个匹配项时，用 `--model <简称>` 指定其中匹配的一项。查看历史和执行追踪仍可离线完成。
- 最终确认时若有正在运行的工作、待审批或未成功处理的结果，先在当前会话中处理。后台通知因模型调用失败时，可在当前会话提交一条普通消息重试，再进行切换。新会话可用 `/mcp connect-saved` 显式连接该工作区保存的 MCP 服务。

```powershell
.\.venv\Scripts\python.exe -m examples.model_switching
```

离线示例只使用临时数据与模拟模型。[分组设计](../superpowers/specs/2026-12-06-grouped-model-catalog-design.md) · [迁移与回退命令](../superpowers/plans/2026-12-06-grouped-model-catalog.md#任务-5--本机清单迁移与回退)
