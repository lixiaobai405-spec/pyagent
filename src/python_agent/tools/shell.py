"""命令执行与进程生命周期；权限确认由 ToolExecutor 统一负责。"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import signal
import subprocess
import threading
import time

from .base import Tool, object_schema


@dataclass(frozen=True)
class ProcessOutcome:
    output: str
    status: str
    exit_code: int | None = None
    error_type: str | None = None
    timeout_seconds: float | None = None
    cancel_reason: str | None = None

    @classmethod
    def exited(cls, output, code):
        return cls(output, "completed" if code == 0 else "failed", code)

    @classmethod
    def cancelled(cls):
        return cls("Error: command cancelled", "cancelled", cancel_reason="host_close")

    @classmethod
    def coerce(cls, result):
        if isinstance(result, cls):
            return result
        return cls.exited(*result)

    def __iter__(self):
        # Preserve two-value unpacking for direct callers.
        return iter((self.output, self.exit_code))

    def fields(self):
        fields = {"status": self.status, "exit_code": self.exit_code}
        for name in ("error_type", "timeout_seconds", "cancel_reason"):
            value = getattr(self, name)
            if value is not None:
                fields[name] = value
        return fields


class ShellText(str):
    def __new__(cls, text, outcome, cwd, artifact=None):
        result = super().__new__(cls, text)
        result.outcome, result.cwd, result.artifact = outcome, cwd, artifact
        return result


def format_result(output, exit_code):
    if exit_code == 0:
        return f"Exit code: 0\n{output}"
    if exit_code is None:
        return output
    return f"Error: command exited with status {exit_code}\n{output}"


def shell_target(data):
    command = data.get("command", "")
    if "arguments" not in data:
        return command
    return json.dumps([command, *data["arguments"]], ensure_ascii=False)


def _argv_invocation(command, arguments, directory):
    if os.name != "nt":
        return [command, *arguments]
    path = Path(command)
    local = Path(directory) / path
    program = str(local.resolve()) if local.is_file() else (shutil.which(command) or command)
    if Path(program).suffix.lower() not in {".bat", ".cmd"}:
        return [program, *arguments]
    # cmd.exe expands metacharacters even when invoked by another program.
    # Use the explicit shell mode when a batch argument needs shell syntax.
    if any(any(char in value for char in '&|<>^%!"\r\n') for value in (program, *arguments)):
        raise ValueError("Windows batch arguments containing shell syntax require command mode")
    cmd = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
    # Quote even arguments without spaces: cmd also treats commas and equals as batch separators.
    literals = " ".join(f'"{value}"' for value in (program, *arguments))
    return f'"{cmd}" /d /v:off /s /c "{literals}"'


class ShellRunner:
    def __init__(self, root, timeout=120, trace=None):
        self.root = root
        self.timeout = timeout
        self.trace = trace
        self._processes = set()
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self.archive_output = None

    def _stop(self, process, *, include_group=False):
        if process.poll() is not None and (os.name == "nt" or not include_group):
            return
        if os.name == "nt":
            taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
            try:
                subprocess.run([taskkill, "/F", "/T", "/PID", str(process.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=0.8, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            for stop in (process.terminate, process.kill):
                if process.poll() is not None:
                    return
                try:
                    stop()
                    process.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
                except OSError:
                    return
        else:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(process.pid, sig)
                except OSError:
                    return
                time.sleep(0.05)

    def _stream(self, process, step):
        streams = {"stdout": process.stdout, "stderr": process.stderr}
        queue = Queue(maxsize=128)
        done = threading.Event()
        capture = {"stdout": [], "stderr": []}
        render_queue = Queue(maxsize=1024)
        rendering_done = threading.Event()
        stop_rendering = threading.Event()
        dropped = False

        def enqueue_render(method, *args, **kwargs):
            nonlocal dropped
            try:
                render_queue.put_nowait((method, args, kwargs))
            except Full:
                dropped = True

        def render():
            while not stop_rendering.is_set():
                try:
                    method, args, kwargs = render_queue.get(timeout=0.05)
                except Empty:
                    if rendering_done.is_set():
                        return
                    continue
                method(*args, **kwargs)

        def put(item):
            while not done.is_set():
                try:
                    queue.put(item, timeout=0.1)
                    return
                except Full:
                    continue

        def read(name, pipe):
            try:
                while not done.is_set():
                    chunk = pipe.readline(8193)
                    if not chunk:
                        break
                    put((name, chunk))
            except (OSError, ValueError):
                pass
            finally:
                try:
                    pipe.close()
                finally:
                    put((name, None))

        for name, pipe in streams.items():
            threading.Thread(target=read, args=(name, pipe), daemon=True).start()
        renderer = threading.Thread(target=render, daemon=True)
        renderer.start()
        start = time.monotonic()
        last_update = start
        long_line = set()
        finished = 0
        try:
            while finished < len(streams) or process.poll() is None:
                now = time.monotonic()
                if self._closed.is_set():
                    return ProcessOutcome.cancelled()
                if now - start >= self.timeout:
                    raise subprocess.TimeoutExpired(process.args, self.timeout)
                try:
                    name, chunk = queue.get(timeout=min(0.1, self.timeout - (now - start)))
                except Empty:
                    if now - last_update >= 5:
                        enqueue_render(step.show, f"运行中，已用时 {now - start:.0f}s")
                        last_update = now
                    continue
                if chunk is None:
                    finished += 1
                    continue
                last_update = now
                capture[name].append(chunk)
                complete_line = chunk.endswith("\n") or len(chunk) < 8193
                if name not in long_line and not step.private:
                    enqueue_render(step.output, name, chunk, truncated=not complete_line)
                if complete_line:
                    long_line.discard(name)
                else:
                    long_line.add(name)
            if self._closed.is_set():
                return ProcessOutcome.cancelled()
            output = ("".join(capture["stdout"]) + "".join(capture["stderr"])).strip()
            return ProcessOutcome.exited(output or "(no output)", process.returncode)
        finally:
            done.set()
            rendering_done.set()
            renderer.join(timeout=0.5)
            stop_rendering.set()
            if dropped or renderer.is_alive():
                step.omit_output()

    def run_process(self, command, cwd=None, step=None, *, arguments=None):
        outcome = self._run_process(command, cwd or self.root, step, arguments)
        if step is not None:
            step.exit_code = outcome.exit_code
            step.process_status = "ok" if outcome.status == "completed" else outcome.status
            step.process_result = outcome.fields()
        return outcome

    def _run_process(self, command, directory, step, arguments):
        process = None
        include_group = False
        try:
            if self._closed.is_set():
                return ProcessOutcome.cancelled()
            use_shell = arguments is None and os.name != "nt"
            if arguments is not None:
                invocation = _argv_invocation(command, arguments, directory)
            elif os.name == "nt":
                executable = shutil.which("pwsh")
                if not executable:
                    return ProcessOutcome("Error: PowerShell 7 (pwsh) is required on Windows", "start_failed",
                                          error_type="FileNotFoundError")
                invocation = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
            else:
                invocation = command
            with self._lock:
                if self._closed.is_set():
                    return ProcessOutcome.cancelled()
                process = subprocess.Popen(invocation, shell=use_shell, cwd=directory,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       encoding="utf-8", errors="replace",
                                       **({} if os.name == "nt" else {"start_new_session": True}))
                self._processes.add(process)
            if step is not None:
                step.process_started(directory)
                outcome = self._stream(process, step)
                include_group = outcome.status == "cancelled"
                return outcome
            stdout, stderr = process.communicate(timeout=self.timeout)
            if self._closed.is_set():
                include_group = True
                return ProcessOutcome.cancelled()
            return ProcessOutcome.exited((stdout + stderr).strip() or "(no output)", process.returncode)
        except subprocess.TimeoutExpired:
            include_group = True
            return ProcessOutcome(f"Error: Timeout ({self.timeout}s)", "timeout", timeout_seconds=self.timeout)
        except KeyboardInterrupt:
            include_group = True
            raise
        except (OSError, ValueError) as exc:
            status = "start_failed" if process is None else "error"
            return ProcessOutcome(f"Error: {type(exc).__name__}: {exc}", status, error_type=type(exc).__name__)
        finally:
            if process is not None:
                self._stop(process, include_group=include_group)
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
                with self._lock:
                    self._processes.discard(process)

    def render_result(self, outcome, cwd, *, argument_mode=False, output_mode="full",
                      task_id=None, verification_run=None):
        exit_code = outcome.exit_code
        result = format_result(outcome.output, exit_code)
        output_chars = len(result)
        artifact = None
        archive_error = None
        if output_mode == "archive":
            if self.archive_output is None:
                raise ValueError("Archived shell output requires workspace artifact storage")
            try:
                artifact = self.archive_output(task_id or "shell", result)
            except (OSError, ValueError) as exc:
                archive_error = type(exc).__name__
            else:
                result = format_result(f"Full output: {artifact} (read_artifact)", exit_code)
        if argument_mode or artifact or archive_error or outcome.status not in {"completed", "failed"}:
            receipt = {"cwd": str(cwd), **outcome.fields(),
                       "execution": "argv" if argument_mode else "shell"}
            if task_id is not None:
                receipt["task_id"] = task_id
            if artifact is not None:
                receipt["artifact"] = artifact
                receipt["output_chars"] = output_chars
            if archive_error is not None:
                receipt["archive_error"] = archive_error
            result += "\nShell receipt: " + json.dumps(receipt, ensure_ascii=False)
        if verification_run is not None:
            receipt = verification_run.finish(exit_code, task_id=task_id, artifact=artifact,
                                              process_status=outcome.status)
            result += "\nVerification receipt: " + json.dumps(receipt, ensure_ascii=False)
        return ShellText(result, outcome, cwd, artifact)

    def run(self, command, cwd=None, *, arguments=None, output_mode="full", verification_run=None):
        step = self.trace.current_step.get() if self.trace else None
        if arguments is None:
            result = self.run_process(command, cwd, step)
        else:
            result = self.run_process(command, cwd, step, arguments=arguments)
        return self.render_result(ProcessOutcome.coerce(result), cwd or self.root, argument_mode=arguments is not None,
                                  output_mode=output_mode, verification_run=verification_run)

    def tool(self, cwd=None):
        resolve_cwd = cwd or (lambda: self.root)
        def execute(command, run_in_background=False, arguments=None, output_mode="full", retry_failed=False,
                    verification_run=None):
            if arguments is None and output_mode == "full" and verification_run is None:
                return self.run(command, resolve_cwd())
            return self.run(command, resolve_cwd(), arguments=arguments, output_mode=output_mode,
                            verification_run=verification_run)
        fields = {"command": {"type": "string"}, "run_in_background": {"type": "boolean"},
                  "arguments": {"type": "array", "items": {"type": "string"}},
                  "retry_failed": {"type": "boolean",
                                   "description": "Intentionally retry after unchanged repeated process failures."}}
        description = ("Run a shell command (PowerShell 7 on Windows). To run one executable and preserve its "
                       "exit code, set command to the executable and pass its literal arguments as an array. "
                       "After identical failures, retry_failed=true explicitly reruns an unchanged command.")
        if self.archive_output is not None:
            fields["output_mode"] = {"type": "string", "enum": ["full", "archive"]}
            description += (" Default output is full. Explicit archive mode returns a receipt and a reference "
                            "to the complete output retrievable with read_artifact.")
        return Tool(
            "bash", description, object_schema(fields, ["command"]),
            execute, strict_input=True,
        )

    def close(self):
        with self._lock:
            self._closed.set()
            processes = list(self._processes)
        for process in processes:
            self._stop(process)
