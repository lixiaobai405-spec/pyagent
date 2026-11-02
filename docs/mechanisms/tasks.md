# Task System：持久任务板

任务板把模型的“打算做”变成可查询的持久状态。依赖完成后才能认领；同一 owner 同时只有一个任务；只有实际 owner 可以完成它。

## 阅读顺序

1. `src/python_agent/mechanisms/tasks/models.py`：`Task` 数据结构。
2. `store.py`：`.tasks/task_*.json` 原子写入、`.tasks/.lock` 可重入锁。
3. `service.py`：依赖环检测、认领、完成和 turn 边界释放。
4. `tools.py`：模型工具 schema 与普通方法的适配。

## 最小用法

```python
from pathlib import Path
from python_agent.mechanisms.tasks import TaskService, TaskStore

tasks = TaskService(TaskStore(Path("temporary-workspace")))
first = tasks.create_task("准备输入")
second = tasks.create_task("处理输入")
tasks.update_task(second.id, [first.id])
tasks.claim_task(first.id, owner="worker")
tasks.complete_task(first.id, owner="worker")
tasks.release_completed_assignment("worker")
```

`pending → in_progress → completed` 是正常路径。`release_owner()` 把退出队友尚未完成的任务恢复为 `pending`，不会回滚已完成任务。完成任务后仍保留本 turn 的 cwd lease（目录租约）；宿主应在下一模型 turn 前调用 `release_completed_assignment()`，避免同一个工具调用批次突然切换目录。

`TaskService` 用三个显式回调组合其他机制：`assignment_validator(Task) -> Path` 验证工作目录，`completion_guard(owner) -> str | None` 阻止未经审批完成，`assignment_changed(owner)` 使旧审批失效。任务模块不反向导入团队模块。`assignments` 和 `assignment_versions` 是实例状态；跨进程持久任务归属由锁和磁盘文件共同保护。

## 兼容和验证

旧文件的 `id/subject/description/status/owner/blockedBy/worktree` 字段保持不变，缺少可选 `worktree` 的旧文件仍能读取。读取非法 ID 会失败；添加依赖只能在 pending 且无 owner 时进行，且必须引用实际任务并保持无环。

在项目根目录运行离线示例：

```powershell
.\.venv\Scripts\python.exe -m examples.tasks
.venv\Scripts\python.exe -m pytest tests/mechanisms/test_tasks.py -q
```

示例只在自动清理的临时目录写入任务，不读取 `.env`，不访问模型 API。
