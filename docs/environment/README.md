# 技术栈与运行环境

## 技术栈与目录

Python CLI Agent。命令入口为 `python -m python_agent`，源码在 `src/python_agent/`，测试在 `tests/`。[pyproject.toml](../../pyproject.toml) 定义 Python 版本范围、依赖、可选扩展和 CLI 入口，[uv.lock](../../uv.lock) 记录锁定的依赖版本。`dev` 提供测试依赖，`tui` 通过 Textual 提供可选的交互终端界面，`mcp` 提供 MCP SDK，`mcp-weather` 额外提供 IBM 天气服务依赖。

[bootstrap.py](../../src/python_agent/bootstrap.py) 显式组装会话与循环（`core/`）、模型适配（`llm/`）、基础工具（`tools/`）、扩展机制（`mechanisms/`）和底层能力（`infrastructure/`）。前台交互回复使用 Rich 排版，由项目的 `uv.lock` 锁定版本。相关说明见 [架构说明](../architecture.md) 和 [终端回复排版](../mechanisms/terminal_reply.md)。

## 本地开发与验证

- 在仓库根目录运行项目命令。Windows 使用 PowerShell 7（`pwsh`）。工具名 `bash` 沿用课程接口，省略 `arguments` 时按 PowerShell 脚本执行。传入 `arguments` 时执行单个程序并保留进程退出码，Windows 的 `.cmd` 和 `.bat` 由系统 `cmd.exe` 启动。[执行与验收](../mechanisms/verification.md)
- 使用仓库内 `.venv` 的 Python 运行项目、示例和测试。按 [README](../../README.md#环境和安装) 创建隔离环境，并用 `uv` 同步锁定依赖。日常启动可用 `start.cmd` 或 `start.ps1`。
- 使用终端界面时，用 `uv sync --locked --extra tui --inexact` 在项目隔离环境增加 Textual，再以 `pyagent --tui` 启动交互聊天。`--tui` 可与 `--sessions new`、`open`、`continue` 一起使用。[终端执行追踪](../mechanisms/terminal_trace.md#终端界面)
- 消息附件使用锁定的 Pillow 验证图片和读取 Windows 剪贴板，使用 pypdf 在本机子进程中提取 PDF 文本。两者由基础依赖提供。[终端消息附件](../mechanisms/message_attachments.md)
- 按改动选择必要的测试文件或用例。下面是修改 CLI 时可选的定向检查，具体范围以受影响的入口和行为为准。

```powershell
.\.venv\Scripts\python.exe -m python_agent --help
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_cli.py
.\.venv\Scripts\python.exe -m compileall -q src
```

## 配置与默认值

- 配置结构以 [.env.example](../../.env.example) 为准。默认加载启动目录的 `.env`，`--env-file` 可显式指定文件，`--workspace` 独立指定工具工作目录。配置优先级与读取边界见 [项目长期约定](../conventions/README.md#配置联网与用量)。
- `MODEL_PROTOCOL` 默认 `anthropic`，`openai` 对应 Chat Completions，`openai_responses` 对应 Responses。内部消息使用 Anthropic 内容块。仓库的 MiMo 示例使用国内按量地址 `https://api.xiaomimimo.com/anthropic` 和 `mimo-v2.6-flash`。[协议说明](../mechanisms/llm_protocol.md)
- `--model <简称>` 读取 pyagent 的 `model/<厂商>/models.toml`，再应用用户数据目录 `models.toml` 的覆盖。厂商目录的 `.env` 提供对应密钥，`--env-file` 提供通用运行设置。命名模型只使用条目明确配置的代理，省略 `proxy_url` 时直连。[模型切换](../mechanisms/model_switching.md)
- CLI 和启动脚本用 `--workspace` 选择项目目录，省略时使用调用者所在目录。用户数据目录依次取 `--agent-home`、`PYAGENT_HOME`、源码仓库的 `.pyagent-path` 和用户目录下的 `.pyagent`。本机 `.pyagent-path` 指向 `D:\.pyagent`，测试显式使用系统临时目录。离线查询在模型配置加载前完成。[集中存储](../mechanisms/centralized_storage.md)
- 网页工具默认关闭，用 `--web` 或 `ENABLE_WEB=true` 启用。`WEB_SEARCH_PROVIDER` 默认为 `mimo`，可配置 `tavily`。[网页工具配置](../mechanisms/web.md)
- MCP 服务通过 `/mcp connect` 单独连接。高德地图需要 `AMAP_MAPS_API_KEY`，Context7 可匿名连接或使用 `CONTEXT7_API_KEY`。[MCP 接入说明](../mechanisms/mcp.md)
