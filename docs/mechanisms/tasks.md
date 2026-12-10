# Task System：持久任务板

CLI 将任务文件和锁集中保存在当前工作区对应的 `state/tasks/`，任务执行仍从原工作区或其 Git worktree 开始。

普通单人修改可以直接搜索、读取、编辑和验证。需要分工、记录依赖或跨轮跟踪时再使用任务板。主 Agent 使用已创建节点的编号添加依赖。

任务板把模型的“打算做”变成可查询的持久状态。依赖完成后才能认领；同一 owner 同时只有一个任务；只有实际 owner 可以完成它。

## 阅读顺序

1. `src/python_agent/mechanisms/tasks/models.py`：`Task` 数据结构。
2. `store.py`：任务文件原子写入和可重入锁。集中目录使用 `state/tasks/`，直接构造存储时使用工作区的 `.tasks/`。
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

`claim_task_result()` 返回业务状态、请求认领的编号和原因。模型工具认领成功时返回原有文本，发生业务拒绝时返回含 `status=error` 的 JSON，终端追踪记为 `failed`。同一认领者已有在办任务时，`current_task_id` 指向应继续处理的任务。现有 Python 调用者仍可使用返回文本的 `claim_task()`。

旧文件的 `id/subject/description/status/owner/blockedBy/worktree` 字段保持不变，缺少可选 `worktree` 的旧文件仍能读取。读取非法 ID 会失败；添加依赖只能在 pending 且无 owner 时进行，且必须引用实际任务并保持无环。

在项目根目录运行离线示例：

```powershell
.\.venv\Scripts\python.exe -m examples.tasks
.venv\Scripts\python.exe -m pytest tests/mechanisms/test_tasks.py -q
```

示例只在自动清理的临时目录写入任务，不读取 `.env`，不访问模型 API。
