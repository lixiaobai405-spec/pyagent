# Tools（工具）

## 目的

模型返回结构化调用，Python 执行真正操作。把模型可见的 schema（结构描述）、注册表和执行器分开，便于替换实现、测试和统一审批。

## 实际入口

- [`tools/base.py`](../../src/python_agent/tools/base.py)：`Tool.schema()`、`object_schema()` 生成模型可见描述。
- [`tools/registry.py`](../../src/python_agent/tools/registry.py)：`ToolRegistry.register()`、`schemas()`、`get()` 管理工具。
- [`tools/executor.py`](../../src/python_agent/tools/executor.py)：`ToolExecutor.execute()` 统一调用与错误返回。
- [`tools/files.py`](../../src/python_agent/tools/files.py)：`FileTools.read/write/edit/glob()`。
- [`tools/shell.py`](../../src/python_agent/tools/shell.py)：`ShellRunner.run_process()`、`tool()`、`close()`。
- [`infrastructure/workspace.py`](../../src/python_agent/infrastructure/workspace.py)：`Workspace.resolve()` 检查路径。

## 数据流

`ToolCall(id, name, input)` → `PreToolUse` → 按名称取 `Tool` → `handler(**input)` → `PostToolUse` → 字符串结果。执行器把普通异常转为 `Error: ...`，调用循环仍需将结果与原 `tool_use_id` 配对。后台 Shell 通过后台管理器派发。

## Python 学习点

`dataclass` 保存工具元数据；函数作为对象注入 `handler`；`**kwargs` 展开模型参数；注册表通过组合扩展工具集合。schema 用于描述接口，当前执行器仅检查输入是否为字典，不提供完整 JSON Schema 校验。

## 离线示例

在项目根运行：

```powershell
.\.venv\Scripts\python.exe -m examples.tool_use
```

[`tool_use.py`](../../examples/tool_use.py) 在临时目录写入、读取并编辑文件，最后验证实际内容。没有模型、网络或 Shell 调用。

## 边界

`Workspace.resolve()` 是文件工具的路径边界；Shell 使用真实操作系统权限，不构成完整安全沙箱。Windows 的工具名仍是 `bash`，实际使用 PowerShell 7。执行器须接上权限钩子才能启用审批策略，见 [permissions](permissions.md)。
