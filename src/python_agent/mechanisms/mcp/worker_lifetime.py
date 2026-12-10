"""Tie the real Windows Python worker to its virtualenv launcher."""

import os
import sys
import threading


def watch_windows_parent():
    if sys.platform != "win32":
        return
    import _winapi

    # The venv launcher can spawn this worker before the SDK assigns the launcher
    # to its Windows Job. A process handle tracks the original parent even if its PID is reused.
    try:
        parent = _winapi.OpenProcess(0x00100000, False, os.getppid())  # SYNCHRONIZE
    except OSError as error:
        if error.winerror == 87:  # parent already exited
            os._exit(0)
        raise

    def wait_for_parent_exit():
        try:
            ended = _winapi.WaitForSingleObject(parent, _winapi.INFINITE) == _winapi.WAIT_OBJECT_0
        finally:
            _winapi.CloseHandle(parent)
        if ended:
            os._exit(0)

    threading.Thread(target=wait_for_parent_exit, name="mcp-parent-watch", daemon=True).start()
