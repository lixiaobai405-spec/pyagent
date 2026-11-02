"""后台命令立即返回 task id，完成通知稍后回到同一会话。"""

from dataclasses import dataclass
import threading

from ..tools.shell import format_result


@dataclass
class BackgroundTask:
    id: str
    call: object
    cwd: object
    status: str = "running"
    output: str = ""


class BackgroundManager:
    def __init__(self, shell, hooks, cwd):
        self.shell = shell
        self.hooks = hooks
        self.cwd = cwd
        self.tasks = {}
        self._threads = []
        self._counter = 0
        self._lock = threading.Lock()

    def start(self, call):
        if call.name != "bash":
            raise ValueError("only bash can run in the background")
        cwd = self.cwd()  # 在派发时固定，避免后续任务切换改变执行目录。
        with self._lock:
            self._counter += 1
            ident = f"bg_{self._counter:04d}"
            task = BackgroundTask(ident, call, cwd)
            self.tasks[ident] = task
        def worker():
            try:
                output, code = self.shell.run_process(call.input["command"], cwd)
                result = format_result(output, code)
                status = "completed" if code == 0 else "failed"
                self.hooks.trigger("PostToolUse", call, result)
            except Exception as exc:
                result, status = f"Error: {type(exc).__name__}: {exc}", "failed"
            with self._lock:
                task.output, task.status = result, status
        thread = threading.Thread(target=worker, daemon=True)
        self._threads.append(thread)
        try:
            thread.start()
        except Exception:
            with self._lock:
                self.tasks.pop(ident, None)
            raise
        return ident

    def has_running(self):
        with self._lock:
            return any(task.status == "running" for task in self.tasks.values())

    def has_pending(self):
        with self._lock:
            return any(task.status != "running" for task in self.tasks.values())

    def is_busy(self, cwd):
        with self._lock:
            return any(task.status == "running" and task.cwd == cwd for task in self.tasks.values())

    def collect_results(self):
        with self._lock:
            ready = [task for task in self.tasks.values() if task.status != "running"]
            for task in ready:
                self.tasks.pop(task.id)
        return [f"<task_notification>\n  <task_id>{task.id}</task_id>\n  <status>{task.status}</status>\n"
                f"  <command>{task.call.input['command']}</command>\n  <summary>{task.output[:50000]}</summary>\n</task_notification>"
                for task in ready]

    def close(self):
        self.shell.close()
        for thread in self._threads:
            thread.join(timeout=0.2)
