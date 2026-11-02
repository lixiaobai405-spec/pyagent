# Task-bound Worktrees：任务绑定工作目录

Git worktree（工作树）让一个 Git 仓库同时拥有多个 checkout。这里每个任务绑定独立的 `wt/<name>` 分支和 `.worktrees/<name>` 目录；文件工具从任务归属动态解析 cwd（当前工作目录）。

## 阅读顺序

阅读 `src/python_agent/mechanisms/worktrees.py` 的 `validate_worktree_name()`、`_registry()`、`task_cwd()`、`cwd_for_owner()`，再看创建与移除方法。该模块依赖 `TaskService`，不导入团队或模型。

```python
worktrees = WorktreeService(repository_root, tasks)
worktrees.create_worktree("research", task.id)
tasks.claim_task(task.id, owner="worker")
cwd = worktrees.cwd_for_owner("worker")
```

构造服务只注入任务目录验证器，不执行 Git 操作。创建操作要求仓库根目录、pending 且无 owner 的实际任务、安全名称、未占用目录和分支。认领时再次检查 Git registry（注册表）及预期分支；损坏绑定直接失败，不回落到仓库根目录执行工具。

完成任务后，当前 turn 仍使用原 cwd，直到宿主释放任务 lease。移除操作拒绝 active task、未释放的目录 lease、运行中的后台命令和未明确允许丢弃的修改（包括 ignored 文件）。后台服务可通过 `background_busy(Path) -> bool` 注入。成功移除只删除 checkout 并清除任务绑定，始终保留分支。

Git add 或持久化中途失败时返回 partial success/error 信息，保留可能有价值的 Git 数据供手动检查，不自动执行危险清理。

## 离线学习和验证

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m examples.worktrees
.venv\Scripts\python.exe -m pytest tests/mechanisms/test_worktrees.py -q
```

示例仅在自己创建的临时 Git 仓库中创建一次 baseline commit、创建/移除 worktree，然后清理整个临时目录。它不会对当前项目执行 Git 操作，也不访问网络。
