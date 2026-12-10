"""后台命令立即返回 task id，完成通知稍后回到同一会话。"""

from dataclasses import dataclass
import json
import threading
from time import monotonic

from ..tools.base import Tool, object_schema
from ..tools.shell import ProcessOutcome, format_result, shell_target


@dataclass
class BackgroundTask:
    id: str
    call: object
    cwd: object
    status: str = "running"
    output: str = ""
    outcome: ProcessOutcome | None = None
    source_run: str | None = None


class BackgroundNotice(str):
    def __new__(cls, text, task):
        notice = super().__new__(cls, text)
        notice.task_id, notice.call_id, notice.source_run = task.id, task.call.id, task.source_run
        return notice


class BackgroundManager:
    def __init__(self, shell, hooks, cwd, *, repetition=None):
        self.shell = shell
        self.hooks = hooks
        self.cwd = cwd
        self.repetition = repetition
        self.tasks = {}
        self._threads = []
        self._counter = 0
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._delivered = {}

    def start(self, call, *, step=None, verification_run=None):
        if call.name != "bash":
            raise ValueError("only bash can run in the background")
        cwd = self.cwd() if verification_run is None else verification_run.cwd
        epoch = self.repetition.epoch if self.repetition is not None else None
        with self._lock:
            self._counter += 1
            ident = f"bg_{self._counter:04d}"
            task = BackgroundTask(ident, call, cwd, source_run=step.run.id if step is not None else None)
            self.tasks[ident] = task
        if step is not None:
            step.background_started(ident)

        def worker():
            try:
                positional = (call.input["command"], cwd) if step is None else (call.input["command"], cwd, step)
                kwargs = {"arguments": call.input["arguments"]} if "arguments" in call.input else {}
                outcome = ProcessOutcome.coerce(self.shell.run_process(*positional, **kwargs))
                output_mode = call.input.get("output_mode", "full")
                if (kwargs or output_mode != "full" or verification_run is not None
                        or outcome.status not in {"completed", "failed"}):
                    result = self.shell.render_result(outcome, cwd, argument_mode=bool(kwargs),
                                                      output_mode=output_mode, task_id=ident,
                                                      verification_run=verification_run)
                else:
                    result = format_result(outcome.output, outcome.exit_code)
                self.hooks.trigger("PostToolUse", call, result)
            except Exception as exc:
                result = f"Error: {type(exc).__name__}: {exc}"
                outcome = ProcessOutcome(result, "error", error_type=type(exc).__name__)
                if verification_run is not None:
                    verification_run.finish(None, task_id=ident, process_status=outcome.status)
                if step is not None:
                    step.process_status = "error"
                    step.process_result = outcome.fields()
            if self.repetition is not None:
                self.repetition.shell(call, cwd, outcome, epoch)
            if step is not None:
                step.returned(result)
                step.finish(step.process_status or "failed")
            with self._changed:
                task.output, task.status, task.outcome = result, outcome.status, outcome
                self._changed.notify_all()
        thread = threading.Thread(target=worker, daemon=True)
        self._threads.append(thread)
        try:
            thread.start()
        except Exception:
            with self._lock:
                self.tasks.pop(ident, None)
            if verification_run is not None:
                verification_run.finish(None, task_id=ident)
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
                self._delivered[task.id] = task.outcome.fields()
            while len(self._delivered) > 128:
                del self._delivered[next(iter(self._delivered))]
        return [BackgroundNotice(f"<task_notification>\n  <task_id>{task.id}</task_id>\n  <status>{task.status}</status>\n"
                f"  <command>{shell_target(task.call.input)}</command>\n"
                f"  <exit_code>{task.outcome.exit_code if task.outcome.exit_code is not None else 'unavailable'}</exit_code>\n"
                f"  <summary>{task.output}</summary>\n</task_notification>", task)
                for task in ready]

    def wait(self, task_id, timeout_seconds=30, *, stop_event=None):
        deadline = monotonic() + timeout_seconds
        with self._changed:
            while True:
                task = self.tasks.get(task_id)
                if task is None:
                    previous = self._delivered.get(task_id)
                    if previous is None:
                        return {"task_id": task_id, "status": "unknown"}
                    return {"task_id": task_id, **previous, "notification": "delivered"}
                if task.status != "running":
                    return {"task_id": task_id, **task.outcome.fields(), "notification": "pending"}
                if stop_event is not None and stop_event.is_set():
                    return {"task_id": task_id, "status": "interrupted"}
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return {"task_id": task_id, "status": "running"}
                self._changed.wait(min(remaining, 0.2) if stop_event is not None else remaining)

    def tools(self, stop_event):
        def wait_background(task_id, timeout_seconds=30):
            return json.dumps(self.wait(task_id, timeout_seconds, stop_event=stop_event), ensure_ascii=False)
        return [Tool("wait_background",
                     "Wait in the host for a background task ID, without invoking a shell or reading logs. "
                     "The result contains status only; full output arrives once via the normal task_notification.",
                     object_schema({"task_id": {"type": "string", "pattern": "^bg_[0-9]{4,}$"},
                                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 60}},
                                   ["task_id"]), wait_background, strict_input=True)]

    def close(self):
        self.shell.close()
        for thread in self._threads:
            thread.join(timeout=0.2)
