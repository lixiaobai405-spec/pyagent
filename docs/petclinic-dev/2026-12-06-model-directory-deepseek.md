# 按厂商组织模型清单与 DeepSeek 接入

- 类别：功能改进
- 状态：已确认
- 更新日期：2026-12-07

## 实施前的入口

pyagent 原先从 Agent Home（用户数据目录）的 `models.toml` 加载命名模型，校验和菜单只识别 OpenAI 与 MiMo。DeepSeek 的 Chat Completions 协议已有工具调用往返验收记录。[历史联调](../verification.md#openai-协议适配验收记录)

## 厂商目录

```text
model/
├── README.md
├── deepseek/
│   ├── models.toml
│   └── .env
├── mimo/
│   ├── models.toml
│   └── .env
└── openai/
    ├── models.toml
    └── .env
```

每个厂商清单沿用 `[providers.<厂商>]` 和 `[models.<简称>]`。厂商表定义共享连接，每个模型条目保存简称和模型 ID。对应厂商目录的 `.env` 用于保存本机密钥。`git check-ignore` 核对了三个 `.env` 路径，仓库随清单提供 `.env.example` 模板。

加载器以 pyagent 自身源码目录为起点读取厂商文件。本机 `models.toml` 按字段覆盖同名厂商连接，整条覆盖同名模型，并可扩展自用模型。Petclinic 等工作区通过同一启动器使用这份清单。已登记的 OpenAI 和 MiMo 模型保留了简称、端点、协议和模型 ID，便于现有会话续接。

## DeepSeek 首批配置

```toml
[providers.deepseek]
protocol = "openai"
base_url = "https://api.deepseek.com"
credential = { file = ".env", env = "DEEPSEEK_API_KEY" }

[models.deepseek-flash]
provider = "deepseek"
model = "deepseek-flash"

[models.deepseek-pro]
provider = "deepseek"
model = "deepseek-v4-pro"
```

`protocol = "openai"` 选用 Chat Completions 适配器。`LLM_KEEP_REASONING` 默认开启。DeepSeek 的思考模式在带工具的后续请求中需要保留 `reasoning_content`。[DeepSeek 接入参数](https://api-docs.deepseek.com/) · [DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode/#tool-calls)

## 代理、密钥和切换

OpenAI 的本机代理位于 `D:\.pyagent\models.toml` 的 `[providers.openai]` 表。MiMo 和 DeepSeek 可分别在同一文件的 `[providers.mimo]` 和 `[providers.deepseek]` 表设置自己的 `proxy_url`。本机清单可以只覆盖 `proxy_url`，模型条目的完整连接依然会校验。

三个厂商 `.env` 对应 `OPENAI_API_KEY`、`MIMO_API_KEY`、`DEEPSEEK_API_KEY`。厂商清单中的 `file = ".env"` 指向同目录文件，Agent Home 提供的 `credential.file` 相对路径从 Agent Home 解析。本机 OpenAI 和 MiMo 已有的 `credential` 覆盖继续生效。切换到厂商目录的密钥时，先填写对应 `.env`，再移除旧覆盖。菜单在选中模型时才解析对应的凭据。

`/model` 按厂商显示可选模型和「代理」或「直连」状态，也支持 `/model use <简称>`。确认后在同一工作区开启新会话，可选择带入问答。每次切换按选中的连接配置创建客户端。代理有值时使用该厂商的代理，省略时直连。两种方式都忽略环境代理，OpenAI 的代理不会传给 DeepSeek。[切换机制](../mechanisms/model_switching.md#切换与续接)

## 2026-12-07 验证记录

以下四个测试文件共 94 项通过，覆盖厂商清单合并、相对密钥路径、DeepSeek 与 OpenAI 的菜单切换、三种模型协议的环境代理隔离，以及旧启动入口的兼容行为。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_model_profiles.py tests/integration/test_model_profiles_cli.py tests/integration/test_model_switching.py tests/llm/test_providers.py
.\.venv\Scripts\python.exe -m examples.model_switching
```

离线切换示例通过，模拟在同一终端切换并带入问答，随后续接新会话。以 Petclinic 为当前目录，通过 pyagent 的项目解释器只读检查本机清单时，`openai-sol-62` 和 `openai-terra-61` 显示代理，`mimo-flash`、`deepseek-flash` 和 `deepseek-pro` 显示直连，清单无配置错误。

### DeepSeek Flash 真实连通验证

用户填好 `model/deepseek/.env` 并授权发送一句问候后，在 Petclinic 工作区用 pyagent 的单次任务入口向 `deepseek-flash` 发送「你好」。根据命名配置直连 `https://api.deepseek.com`。命令退出码为 0，终端报告请求 1 次、失败 0 次、输入 2,977 token、输出 61 token，预估费用未知。

回复开头为「你好！我是你的编码助手，当前工作区是 Spring PetClinic 项目。」这次验证覆盖 Flash 的认证、连通和文本回复。Pro 与真实工具调用留待单独验证。[厂商配置指南](../../model/README.md)
