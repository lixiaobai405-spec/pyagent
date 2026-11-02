"""命令执行与进程生命周期；权限确认由 ToolExecutor 统一负责。"""

import os
import shutil
import signal
import subprocess
import threading
import time

from .base import Tool, object_schema


def format_result(output, exit_code):
    if exit_code == 0:
        return f"Exit code: 0\n{output}"
    if exit_code is None:
        return output
    return f"Error: command exited with status {exit_code}\n{output}"


class ShellRunner:
    def __init__(self, root, timeout=120):
        self.root = root
        self.timeout = timeout
        self._processes = set()
        self._lock = threading.RLock()

    def _stop(self, process):
        if process.poll() is not None:
            return
        if os.name == "nt":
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

    def run_process(self, command, cwd=None):
        process = None
        try:
            if os.name == "nt":
                executable = shutil.which("pwsh")
                if not executable:
                    return "Error: PowerShell 7 (pwsh) is required on Windows", None
                invocation = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
            else:
                invocation = command
            process = subprocess.Popen(invocation, shell=os.name != "nt", cwd=cwd or self.root,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       encoding="utf-8", errors="replace",
                                       **({} if os.name == "nt" else {"start_new_session": True}))
            with self._lock:
                self._processes.add(process)
            stdout, stderr = process.communicate(timeout=self.timeout)
            return (stdout + stderr).strip()[:50000] or "(no output)", process.returncode
        except subprocess.TimeoutExpired:
            return f"Error: Timeout ({self.timeout}s)", None
        except OSError as exc:
            return f"Error: {type(exc).__name__}: {exc}", None
        finally:
            if process is not None:
                self._stop(process)
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
                with self._lock:
                    self._processes.discard(process)

    def run(self, command, cwd=None):
        return format_result(*self.run_process(command, cwd))

    def tool(self, cwd=None):
        resolve_cwd = cwd or (lambda: self.root)
        def execute(command, run_in_background=False):
            return self.run(command, resolve_cwd())
        return Tool("bash", "Run a command (PowerShell 7 on Windows).",
                    object_schema({"command": {"type": "string"}, "run_in_background": {"type": "boolean"}}, ["command"]), execute)

    def close(self):
        with self._lock:
            processes = list(self._processes)
        for process in processes:
            self._stop(process)
