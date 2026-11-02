# Background（后台任务）

## 目的

长命令启动后立即返回任务编号，完成结果稍后作为通知送回会话，让模型无需在一次工具调用中一直等待。

## 实际入口

[`mechanisms/background.py`](../../src/python_agent/mechanisms/background.py)：`BackgroundManager.start()`、`has_running()`、`has_pending()`、`collect_results()`、`close()`；[`tools/executor.py`](../../src/python_agent/tools/executor.py) 识别 Shell 的 `run_in_background=True`。

## 数据流

执行器先完成 `PreToolUse` 检查 → 后台管理器固定当前 cwd（工作目录）并分配任务编号 → 工作线程调用 `shell.run_process()` → 保存退出码对应的完成状态和输出 → `collect_results()` 取出并移除完成任务 → 主循环接收 `task_notification`。完成后的 `PostToolUse` 在工作线程触发。

## Python 学习点

`threading.Thread` 执行并发 I/O；`Lock` 保护计数器和任务表；派发时捕获 cwd 防止后续目录切换影响任务。`finally` 确保示例调用 `close()`。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.background
```

[`background.py`](../../examples/background.py) 使用正式 `BackgroundManager` 和本地 `FakeShell`，返回固定输出与退出码。示例实际启动 Python 工作线程，但不会启动命令进程；等待有两秒上限。

## 边界

直接调用 `start()` 不自行做权限检查，正常流程必须经执行器。后台任务保存在内存，进程退出后不会自动恢复。`collect_results()` 每个结果只取一次。真实 Shell 使用宿主权限，后台执行不增加沙箱保护；`close()` 请求清理进程并做有限等待，不保证强制终止任意自定义 Python 回调。
