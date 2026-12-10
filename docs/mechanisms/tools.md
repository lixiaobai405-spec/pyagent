# Tools（工具）

## 目的

模型返回结构化调用，Python 执行真正操作。把模型可见的 schema（结构描述）、注册表和执行器分开，便于替换实现、测试和统一审批。

## 实际入口

- [`tools/base.py`](../../src/python_agent/tools/base.py)：`Tool.schema()`、`object_schema()` 生成模型可见描述。`Tool.input_error()` 校验显式启用严格输入的工具。
- [`tools/registry.py`](../../src/python_agent/tools/registry.py)：`ToolRegistry.register()`、`schemas()`、`get()` 管理工具。
- [`tools/executor.py`](../../src/python_agent/tools/executor.py)：`ToolExecutor.execute()` 统一调用与错误返回。
- [`tools/files.py`](../../src/python_agent/tools/files.py)：`FileTools.read/write/edit/glob()`。
- [`tools/repo_map.py`](../../src/python_agent/tools/repo_map.py)：按目录读取 Python 定义、行号和说明，见 [代码库地图](repo_map.md)。
- [`tools/search.py`](../../src/python_agent/tools/search.py) 用 `search_text` 对选定文件或目录做区分大小写的字面搜索。查找工作目录内文件返回相对路径，显式搜索外部位置返回绝对路径。
- [`tools/shell.py`](../../src/python_agent/tools/shell.py)：`ShellRunner.run_process()`、`tool()`、`close()`。
- [`infrastructure/workspace.py`](../../src/python_agent/infrastructure/workspace.py)：`Workspace.resolve()` 检查路径。

## 数据流

`ToolCall(id, name, input)` → 按名称取 `Tool` → 校验参数 → 权限检查 → `PreToolUse` → `handler(**input)` → `PostToolUse` → 字符串结果。执行器把参数错误和普通异常转为 `Error: ...`，调用循环仍将结果与原 `tool_use_id` 配对。后台 Shell 在审批和钩子通过后由后台管理器派发。

## Python 学习点

`dataclass` 保存工具元数据，函数作为对象注入 `handler`，`**kwargs` 展开模型参数。`bash` 要求字符串 `command`，可传入字符串数组 `arguments`、布尔值 `run_in_background` 和 `output_mode`。`bash` 和 `search_text` 显式启用严格校验，额外字段在审批前被拒绝，追踪保存失败原因摘要。[执行与验收](verification.md)

`search_text(query, path=".", include=..., limit=50)` 接受相对或绝对的文件与目录路径，`include` 按文件名匹配，`limit` 最大为 200。Git 工作区通过 `git ls-files` 枚举已跟踪文件和尚未跟踪且未被忽略的文件，普通目录使用 Python 遍历。搜索跳过链接、常见凭据文件、构建目录和二进制文件，并按候选数、读取量和输出量限制单次搜索。结果受限时提示缩小范围。命中后可用 `read_file` 查看上下文。[Petclinic 验收](../petclinic-dev/2026-12-06-pyagent-harness-improvement-plan.md#第二阶段验收结果)

## 离线示例

在项目根运行：

```powershell
.\.venv\Scripts\python.exe -m examples.tool_use
```

[`tool_use.py`](../../examples/tool_use.py) 在临时目录演示写入、读取、编辑、按行搜索和参数错误。无效的 `bash` 调用在审批及 Shell 进程启动前返回错误。示例在本地离线运行。

## 边界

`read_file`、`search_text` 和 `glob` 接受明确指定的工作区外路径。普通模式下 `write_file` 和 `edit_file` 受工作区边界约束，`full-access` 允许写入当前操作系统账号有权访问的位置。Windows 上 `bash` 的脚本模式运行 PowerShell 7，带 `arguments` 的调用按单程序执行。[权限机制](permissions.md)
