# 厂商模型配置

`pyagent --model <简称>` 和 `/model` 从此目录加载模型清单。在 Petclinic 等其他工作区启动 pyagent 时也使用这份清单。

| 厂商 | 模型清单 | 本机密钥文件 | 变量 |
| --- | --- | --- | --- |
| OpenAI | [models.toml](openai/models.toml) | `openai/.env` | `OPENAI_API_KEY` |
| MiMo | [models.toml](mimo/models.toml) | `mimo/.env` | `MIMO_API_KEY` |
| DeepSeek | [models.toml](deepseek/models.toml) | `deepseek/.env` | `DEEPSEEK_API_KEY` |

首次配置时，若对应 `.env` 不存在，复制同目录的 `.env.example` 并填写密钥。`.env` 由 Git 忽略。已在 Agent Home（用户数据目录）的 `models.toml` 指定 `credential` 时，沿用该来源。要改用厂商目录的 `.env`，先填好新文件，再删除本机清单对应条目的旧 `credential` 覆盖。

本机代理配置写在 Agent Home 的 `models.toml`。这台机器的路径是 `D:\.pyagent\models.toml`。例如在已有 `[providers.openai]` 表内编辑 `proxy_url`，下面的地址是示例。

```toml
[providers.openai]
proxy_url = "http://127.0.0.1:7890"
```

`[providers.mimo]` 和 `[providers.deepseek]` 也可单独配置代理。命名模型按合并后的厂商配置创建连接。有有效 `proxy_url` 时走该代理，省略该字段时直连。两种连接都忽略 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 和 `NO_PROXY`。`/model` 会显示每个模型的「代理」或「直连」。

填好 DeepSeek 密钥后，在交互终端输入 `/model use deepseek-flash` 或 `/model use deepseek-pro`。首次加载新版时，重新启动 pyagent 进程即可。

[配置优先级与会话切换](../docs/mechanisms/model_switching.md)
