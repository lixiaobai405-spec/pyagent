# Shell 与四个文件工具的输入和返回

- 类别：功能现状
- 状态：已核实
- 更新日期：2026-12-08

模型提交工具名、调用 ID 和 JSON 参数对象。pyagent 从注册表查找工具，执行参数及权限检查，再调用 Python 实现。普通工具返回字符串，与原调用 ID 配对。Responses 协议把结果写进 `function_call_output` 的 `output`。[工具总览](../mechanisms/tools.md)

| 工具 | 参数 | 返回与边界 |
| --- | --- | --- |
| `bash` | 必填 `command` 字符串。可选 `run_in_background` 布尔值，默认 `false`。 | Windows 前后台共用 PowerShell 7 执行器。前台等待进程结束后返回退出状态与文本。后台派发通过权限检查后立即返回任务 ID，稍后向会话注入含命令、状态和结果的完成通知。当前用户轮次的 `no-prompt` 同时适用于前台和后台。 |
| `read_file` | 必填 `path`。可选 `offset` 和 `limit`，按行计算，`offset=0` 从首行开始。 | 省略范围时返回 UTF-8 原文，保留原换行和末尾换行。范围读取用 LF 拼接正文，指定上限且还有剩余行时追加提示。当前实现先读取整文件。 |
| `edit_file` | 必填 `path`、`old_text`、`new_text`，均为字符串。 | 将 CRLF 统一参与比较后，逐字匹配并替换第一处。匹配成功返回 `Edited <path>`，找不到返回 `Error: text not found in <path>`。写回整个文件，不返回 diff。 |
| `search_text` | 必填非空单行 `query`。可选相对文件或目录 `path`，默认 `.`。可选按文件名匹配的 `include` 和命中上限 `limit`，默认 50，可设 1 到 200。 | 区分大小写的字面查找，每个命中行返回 `相对路径:行号:片段`，行号从 1 开始。受扫描或返回上限约束时附缩小范围提示。 |
| `glob` | 必填路径通配模式 `pattern`。 | 匹配路径名，排序去重，每行一项。最多展示 200 项，更多时追加提示。工作区边界过滤与 `search_text` 的 Git 忽略规则是两套机制。 |

当前 `bash` 与 `search_text` 启用执行器的严格参数校验，三个基础文件工具声明参数类型和必填字段，由处理函数和统一异常路径处理运行错误。自动上下文压缩关闭后，模型收到的是上述工具实际返回的字符串。定位工具自身仍有结果上限。通过临时 UTF-8 文件离线验证了 CRLF 原样读取、范围提示、搜索结果、大小写区分、路径匹配和仅替换首处。[文件工具](../../src/python_agent/tools/files.py) · [文本搜索](../../src/python_agent/tools/search.py) · [后台派发](../../src/python_agent/mechanisms/background.py)

## 工作区外的文件修改

- `write_file` 和 `edit_file` 必须通过工作区路径检查，包括绝对路径、`..` 和解析后指向外部的符号链接。`/permissions no-prompt` 不会改变文件工具的路径检查。[工作区路径解析](../../src/python_agent/infrastructure/workspace.py#L22) · [工具权限检查](../../src/python_agent/mechanisms/permissions.py#L90)
- `bash` 从当前工具工作目录启动进程，实际文件访问受操作系统账号权限约束。通过命令检查与会话审批的命令可以写入工作区外。新会话默认 `ask`，`no-prompt` 免除符合条件的 Shell 交互审批。正常编辑其他项目时，在目标项目目录启动新的 pyagent 会话。[启动子进程](../../src/python_agent/tools/shell.py#L236) · [会话审批模式](../mechanisms/permissions.md#选择审批方式)
- 用户可通过 `/attach` 明确指定工作区外的绝对文件路径，用于生成消息附件快照。文件工具的写入权限独立检查。[附件用法](../mechanisms/message_attachments.md)

### 工作区外读取与完全访问模式（已确认）

用户确认普通模式可以通过明确路径读取外部文件，`full-access` 持久应用于同一 Agent Home 的所有会话，并免除本机 Shell 和已接入 MCP 的 pyagent 审批。[设计](../superpowers/specs/2026-12-08-global-full-access-design.md) · [权限用法](../mechanisms/permissions.md)
