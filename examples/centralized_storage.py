"""在系统临时目录演示集中保存追踪和用量，模型响应由本地构造。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.trace.store import TraceStore
from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore


def main():
    with TemporaryDirectory(prefix="python-agent-state-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        agent_home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(agent_home, workspace)
        traces = TraceStore(workspace, storage=storage)
        usage = UsageStore(workspace, storage=storage)
        recorder = UsageRecorder(usage, None)

        assert agent_home.lookup(workspace) is None
        with recorder.turn() as turn_id:
            traces.append(turn_id, [{"event": "run_start", "source": "user"}])
            recorder.request(
                lambda: SimpleNamespace(
                    model="demo-model",
                    usage=SimpleNamespace(input_tokens=5, output_tokens=2),
                ),
                "anthropic",
                "demo-model",
            )
            traces.append(turn_id, [{"event": "run_end", "status": "allow", "elapsed": 0}])

        entry = agent_home.lookup(workspace)
        assert entry is not None
        state = agent_home.directory(entry)
        assert (state / "state" / "usage" / "requests.jsonl").is_file()
        events, skipped = traces.read(turn_id)
        assert skipped == 0 and events[-1]["status"] == "allow"
        print(f"工作区 ID {entry.id}")
        print(f"执行轮次 ID {turn_id}")
        print(UsageService(usage).report_for_turn(turn_id))


if __name__ == "__main__":
    main()
