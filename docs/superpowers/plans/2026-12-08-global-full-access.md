# pyagent 全局完全访问实施计划

**目标**　允许显式跨工作区读取，增加持久的全局 `full-access`。

**架构**　`PermissionPolicy` 在调用时读取 Agent Home 的共享标记。文件工具和权限检查共用 `Workspace.resolve` 的访问选项。底层命令与 MCP 客户端沿用现有执行路径。

**技术栈**　Python、现有原子 JSON 写入和文件锁、pytest。

## 任务

- [x] 在 `infrastructure/workspace.py`、`tools/files.py` 和 `tools/search.py` 支持显式指定外部读取路径，继续限制普通模式写入并保留文本搜索上限。
- [x] 在 `mechanisms/permissions.py` 持久化全局标记，接入 `bootstrap.py`、`permissions_cli.py` 和跟踪显示。验证普通模式、完全访问和全局撤销。
- [x] 使用两个临时工作区、一个临时 Agent Home 和模拟 MCP 运行离线测试。核对普通会话和 TUI 共用 `/permissions`。更新机制文档、示例和交付进度。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/tools/test_tools.py tests/tools/test_search_text.py tests/integration/test_full_access.py tests/integration/test_session_cli.py
.\.venv\Scripts\python.exe -m examples.permissions
```

本轮定向组合 99 项通过，1 项既有手动用例跳过。[验收记录](../../progress/0036-global-full-access.md)
