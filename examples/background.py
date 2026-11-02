"""正式后台管理器配合假 Shell；不创建进程、不执行命令。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import time

from python_agent.core.models import ToolCall
from python_agent.mechanisms.background import BackgroundManager
from python_agent.mechanisms.hooks import HookRegistry


class FakeShell:
    def run_process(self, command, cwd):
        return "simulated output; no process was started", 0

    def close(self):
        pass


def main():
    with TemporaryDirectory(prefix="agent-background-") as directory:
        manager = BackgroundManager(FakeShell(), HookRegistry(), lambda: Path(directory))
        try:
            ident = manager.start(ToolCall("demo", "bash", {"command": "SIMULATED COMMAND"}))
            deadline = time.monotonic() + 2
            while manager.has_running() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert not manager.has_running(), "demo worker did not finish"
            notifications = manager.collect_results()
            assert len(notifications) == 1 and ident in notifications[0]
            print(notifications[0])
            assert not manager.has_pending()
        finally:
            manager.close()


if __name__ == "__main__":
    main()
