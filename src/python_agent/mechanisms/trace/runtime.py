"""Publish execution events without changing tool results or model messages."""

from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time

from ...tools.shell import shell_target
from .evidence import diagnostic_payload, request_evidence, text_fields
from .privacy import TracePrivacy
from .store import RUN_ID


STATUS = {
    "ok": "完成", "failed": "失败", "error": "异常", "denied": "拒绝",
    "timeout": "超时", "cancelled": "已中断", "running": "运行中", "start_failed": "启动失败",
    "repeat_skipped": "重复命令未启动",
    "interrupted": "未结束", "allow": "完成", "achieved": "目标达成",
    "stopped": "已中断", "limit": "达到上限", "defer": "等待后台结果",
    "status": "完成", "needs_input": "等待输入", "verification_incomplete": "验收未完成",
}
FAILED = {"failed", "error", "denied", "timeout", "cancelled", "start_failed"}
APPROVAL_LABELS = {
    "waiting": "等待审批", "approved": "审批通过", "denied": "审批拒绝",
    "unavailable": "审批通道不可用",
    "rules": "按会话规则自动批准", "no-prompt": "按会话模式免审批",
    "full-access": "按全局完全访问模式免审批",
}
OUTPUT_LIMIT = 50_000
OUTPUT_LINES = 1024


def status_label(value):
    return STATUS.get(value, value)


def format_round_elapsed(elapsed):
    seconds = round(elapsed)
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    return f"{minutes}m {seconds}s"


class TraceRecorder:
    def __init__(self, store, *, enabled=False, display=None, secrets=(), show_actions=False,
                 conversation_id=None, event_sink=None, payloads=False):
        if conversation_id is not None and (not isinstance(conversation_id, str) or not RUN_ID.fullmatch(conversation_id)):
            raise ValueError("会话 ID 格式无效。")
        self.store, self.enabled, self.display = store, enabled, display
        self.event_sink = event_sink
        self.conversation_id = conversation_id
        self.privacy = TracePrivacy(secrets, process_environment=enabled)
        self.show_actions = show_actions
        self.payloads = payloads
        self._notifications = {}
        self.current_run = ContextVar("trace_run", default=None)
        self.current_step = ContextVar("trace_step", default=None)
        self.latest_id = None

    @contextmanager
    def turn(self, run_id, kind):
        if not self.enabled:
            yield None
            return
        run = TraceRun(self, run_id)
        self.latest_id = run_id
        token = self.current_run.set(run)
        try:
            fields = {"conversation_id": self.conversation_id} if kind == "user" and self.conversation_id else {}
            run.emit("run_start", source=kind, **fields)
            yield run
        finally:
            self.current_run.reset(token)

    @contextmanager
    def tool(self, call, *, model_tool=None, request=None):
        run = self.current_run.get()
        if run is None:
            yield None
            return
        parent = self.current_step.get()
        step = run.new_step(call, parent, model_tool=model_tool, request=request)
        token = self.current_step.set(step)
        try:
            yield step
        finally:
            self.current_step.reset(token)

    def action(self, text):
        if not self.show_actions or self.current_run.get() is None or self.display is None:
            return False
        preview = self.privacy.text(text, 1400).strip()
        return bool(preview) and self.render(f"Agent：{preview}", transient=True)

    @property
    def main_request(self):
        run = self.current_run.get()
        return run.last_main_request if run is not None else None

    def notification(self, note):
        if self.enabled and hasattr(note, "task_id"):
            digest = text_fields(note)
            self._notifications[digest["sha256"]] = {"task_id": note.task_id, "call_id": note.call_id,
                                                    "source_run": note.source_run, **digest}

    def reply(self, response):
        run = self.current_run.get()
        if run is not None and run.last_main_request is not None:
            text = response.text
            fields = text_fields(text)
            if self.payloads:
                fields["text"] = diagnostic_payload(text, self.privacy)
            run.emit("model_reply", request=run.last_main_request, stop_reason=response.stop_reason,
                     calls=[{"id": self.privacy.text(call.id, 180), "tool": self.privacy.text(call.name, 80)}
                            for call in response.tool_calls], **fields)

    @contextmanager
    def request(self, category, name, purpose, *, protocol=None, payload=None):
        run = self.current_run.get()
        if run is None:
            yield
            return
        step = self.current_step.get()
        fields = {"category": category, "name": self.privacy.text(name, 120),
                  "purpose": self.privacy.text(purpose, 60), "step": step.number if step else None}
        with run.lock:
            run.requests += 1
            number = run.requests
            if category == "model" and purpose == "main":
                run.last_main_request = number
            metadata = {}
            if payload is not None:
                try:
                    metadata = {"protocol": protocol,
                                "input": request_evidence(payload, self._notifications, self.privacy)}
                    if self.payloads:
                        metadata["payload_file"] = self.store.save_payload(
                            run.id, number, diagnostic_payload(payload, self.privacy))
                except (OSError, ValueError, TypeError, AttributeError, RecursionError):
                    metadata["diagnostics_unavailable"] = True
            run.emit("request_start", request=number, **fields, **metadata)
        prefix = "模型" if category == "model" else "搜索服务"
        label = f"[{prefix} #{number} · {run.id[:8]}] {fields['name']}"
        self.render(f"{label} · 等待响应")
        started = time.monotonic()
        status = "ok"
        try:
            yield
        except KeyboardInterrupt:
            status = "cancelled"
            raise
        except BaseException:
            status = "error"
            raise
        finally:
            elapsed = round(time.monotonic() - started, 3)
            run.emit("request_end", request=number, status=status, elapsed=elapsed, **fields)
            self.render(f"{label} · {status_label(status)} · {elapsed:.2f}s")

    def render(self, value, *, transient=False):
        if self.display is not None and (self.event_sink is None or transient):
            try:
                return self.display(value) is not False
            except Exception:
                pass
        return False


class TraceRun:
    def __init__(self, recorder, run_id):
        self.recorder, self.id = recorder, run_id
        self.started = time.monotonic()
        self.lock = threading.RLock()
        self.steps = {}
        self.requests = 0
        self.last_main_request = None
        self.write_failed = False

    def emit(self, event, **fields):
        with self.lock:
            payload = {"event": event, **fields}
            try:
                self.recorder.store.append(self.id, [payload], bounded=True)
            except (OSError, UnicodeError, ValueError):
                if not self.write_failed:
                    self.write_failed = True
                    self.recorder.render(f"[追踪 {self.id[:8]}] 执行记录写入失败。", transient=True)
            if self.recorder.event_sink is not None:
                self.recorder.event_sink(self.id, payload)

    def new_step(self, call, parent, *, model_tool=None, request=None):
        with self.lock:
            step = TraceStep(self, len(self.steps) + 1, call)
            self.steps[step.number] = step
            self.emit("tool_start", step=step.number, tool=step.tool, target=step.target,
                      actor=step.actor, parent=parent.number if parent else None,
                      call_id=self.recorder.privacy.text(call.id, 180),
                      model_tool=self.recorder.privacy.text(model_tool or call.name, 80),
                      request=request)
        self.recorder.render(f"{step.label} {step.target.replace(chr(10), ' ↵ ')}".rstrip())
        return step

    def user_input(self, text):
        fields = text_fields(text)
        if self.recorder.payloads:
            fields["text"] = diagnostic_payload(text, self.recorder.privacy)
        self.emit("user_input", **fields)

    def finish(self, status):
        with self.lock:
            elapsed = round(time.monotonic() - self.started, 3)
            failed = sum(step.status in FAILED for step in self.steps.values())
            pending = sum(step.status == "running" for step in self.steps.values())
            self.emit("run_end", status=status, elapsed=elapsed)
            self.recorder.render(
                f"[追踪 {self.id[:8]}] {status_label(status)} · 工具 {len(self.steps)} 次"
                f" · 异常或拒绝 {failed} 次 · 待结束 {pending} 步 · {format_round_elapsed(elapsed)}"
                f" · /trace {self.id}"
            )


class TraceStep:
    def __init__(self, run, number, call):
        self.run, self.number = run, number
        self.started = time.monotonic()
        self.tool = run.recorder.privacy.text(call.name, 80)
        thread_name = threading.current_thread().name
        self.actor = run.recorder.privacy.text(thread_name, 80) if thread_name.startswith("agent-") else None
        args = call.input if isinstance(call.input, dict) else {}
        keys = {"bash": "command", "read_file": "path", "write_file": "path",
                "edit_file": "path", "glob": "pattern", "repo_map": "path", "search_text": "path", "web_search": "query",
                "mcp_connect": "name", "mcp_disconnect": "name"}
        target = args.get(keys.get(self.tool), "." if self.tool in {"repo_map", "search_text"} else None)
        if call.name == "bash" and "arguments" in args:
            target = shell_target(args)
        self.private = call.name == "bash" and run.recorder.privacy.private_command(target)
        self.target = "[已隐藏敏感命令]" if self.private else run.recorder.privacy.text(target)
        self.status = "running"
        self.process_status = None
        self.process_result = None
        self.result_fields = {}
        self.exit_code = None
        self.background = None
        self.output_chars = 0
        self.output_lines = 0
        self.output_truncated = False
        self.visible_lines = 0
        self.private_streams = set()

    @property
    def label(self):
        actor = f" · {self.background or self.actor}" if self.background or self.actor else ""
        return f"[{self.number:02d} · {self.tool}{actor}]"

    def event(self, event, **data):
        self.run.emit(event, step=self.number, **data)

    def show(self, text):
        self.run.recorder.render(f"{self.label} {text}")

    def process_started(self, cwd):
        directory = self.run.recorder.privacy.text(str(cwd))
        self.event("process_start", cwd=directory)
        self.show(f"执行目录 {directory}")

    def approval(self, status):
        self.event("approval", status=status)
        self.show(APPROVAL_LABELS[status])

    def background_started(self, task_id):
        self.background = task_id
        self.event("background_start", task_id=task_id)
        self.show("后台命令已派发")

    def output(self, stream, raw, *, truncated=False):
        if self.private or self.status != "running":
            return
        if self.output_truncated and (self.output_chars >= OUTPUT_LIMIT or self.output_lines >= OUTPUT_LINES):
            return
        if stream in self.private_streams:
            if "-----END " in raw and "PRIVATE KEY-----" in raw:
                self.private_streams.discard(stream)
            return
        if "-----BEGIN " in raw and "PRIVATE KEY-----" in raw:
            self.private_streams.add(stream)
            raw = "[已隐藏私钥]\n"
        if truncated or len(raw) > 8192:
            text = "[已省略过长输出行]"
        else:
            text = self.run.recorder.privacy.text(raw, 8192)
        remaining = OUTPUT_LIMIT - self.output_chars
        at_limit = len(text) > remaining or self.output_lines >= OUTPUT_LINES
        if at_limit or truncated:
            self.omit_output()
            # 只写完整脱敏后的行，避免把不完整的敏感行加入历史。
            if at_limit:
                return
        self.output_chars += len(text)
        self.output_lines += 1
        with self.run.lock:
            if self.status != "running":
                return
            self.event("tool_output", stream=stream, text=text)
        if self.visible_lines < 60:
            prefix = "[stderr] " if stream == "stderr" else ""
            self.show(f"{prefix}{text.rstrip()}")
        elif self.visible_lines == 60:
            self.show("终端预览已达上限，使用 /trace 展开已保存的输出。")
        self.visible_lines += 1

    def omit_output(self):
        with self.run.lock:
            if not self.output_truncated and self.status == "running":
                self.output_truncated = True
                self.event("output_truncated", limit=OUTPUT_LIMIT, lines=OUTPUT_LINES)

    def returned(self, result):
        self.result_fields = {"result_chars": len(result)}
        if (artifact := getattr(result, "artifact", None)) is not None:
            self.result_fields["artifact"] = artifact

    def finish(self, status, summary=None):
        with self.run.lock:
            if self.status != "running":
                return
            self.status = status
            elapsed = round(time.monotonic() - self.started, 3)
            self.event("tool_end", status=status, elapsed=elapsed, exit_code=self.exit_code,
                       summary=summary, **self.result_fields,
                       **({"process": self.process_result} if self.process_result else {}))
        code = f" · 退出码 {self.exit_code}" if self.exit_code is not None else ""
        suffix = f" · {summary}" if summary else ""
        self.show(f"{status_label(status)} · {elapsed:.2f}s{code}{suffix}")
