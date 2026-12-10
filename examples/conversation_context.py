"""通过正式终端入口离线演示会话说明、记忆排除、重建与续接。"""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from python_agent.cli import main as run_cli
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore
from python_agent.mechanisms.memory import MemoryStore
from python_agent.mechanisms.memory.models import MemoryDraft


def main():
    requests = []

    def complete(**request):
        requests.append(deepcopy(request))
        if "system" in request:
            text = "模拟答复。"
        elif request["messages"][0]["content"].startswith("Select memory records"):
            text = "[0]"
        else:
            text = "[]"
        return SimpleNamespace(content=[{"type": "text", "text": text}], stop_reason="end_turn")

    def create_client(_settings):
        return SimpleNamespace(messages=SimpleNamespace(create=complete), close=lambda: None)

    with TemporaryDirectory(prefix="python-agent-context-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        home = AgentHome(root / "agent-home")
        storage = WorkspaceStorage(home, workspace)
        memory = MemoryStore(workspace / ".memory", storage=storage)
        allowed, _ = memory.create(
            MemoryDraft("实验地址", "project", "地址参考", "实验地址为 127.0.0.1。"), via="manual",
        )
        excluded, _ = memory.create(
            MemoryDraft("旧端口", "project", "旧端口参考", "旧开发端口为 8800。"), via="manual",
        )
        entry = storage.workspace_entry()
        conversations = ConversationStore(home)
        options = ("--workspace", str(workspace), "--agent-home", str(home.root),
                   "--env-file", str(root / "absent.env"), "--trace", "off", "--sessions")

        def run(action, *commands):
            script = iter(commands)

            def read(prompt):
                command = next(script)
                print(f"{prompt}{command}")
                return command

            with patch("builtins.input", read):
                status = run_cli([*options, *action])
            assert status == 0

        provider = replace(PROVIDERS["anthropic"], create_client=create_client)
        environment = {"MODEL_PROTOCOL": "anthropic", "LLM_MODEL": "offline-context", "LLM_API_KEY": "offline-example"}
        omitted = "这是一条临时讨论。"
        selected = "正式实验选用蓝色。"
        note = "当前开发端口为 8801。"
        with patch.dict("os.environ", environment, clear=True), patch.dict(PROVIDERS, {"anthropic": provider}):
            run(("new", "离线上下文示例"), omitted, selected, "/quit")
            [source] = conversations.sessions(entry.id)
            original = conversations.history(entry.id, source.id)

            requests.clear()
            run(("open", source.id), f'/context set "{note}"', f"/context memory exclude {excluded.id}",
                "/context memory list", "/context rebuild --keep 2", "", "/context rebuild --keep 2", "y", "/quit")
            assert not requests
            assert len(conversations.sessions(entry.id)) == 2
            rebuilt = conversations.latest(entry.id)
            assert rebuilt.id != source.id and rebuilt.identity == source.identity and rebuilt.updated_at is None
            [imported] = conversations.baseline(entry.id, rebuilt.id).entries
            assert (imported.source_session_id, imported.source_number, imported.source_turn_id) == (
                source.id, 2, original[1]["turn_id"],
            )
            assert conversations.history(entry.id, source.id) == original
            run(("history", rebuilt.id))

            followup = "概括实验设置。"
            run(("continue",), "/context show", followup, "/quit")
            [main_request] = [request for request in requests if "system" in request]
            assert main_request["messages"] == [
                {"role": "user", "content": selected},
                {"role": "assistant", "content": original[1]["answer"]},
                {"role": "user", "content": followup},
            ]
            assert note in main_request["system"] and allowed.body in main_request["system"]
            assert excluded.description not in main_request["system"] and excluded.body not in main_request["system"]
            auxiliary_prompts = [request["messages"][0]["content"] for request in requests if "system" not in request]
            [recall_prompt] = [prompt for prompt in auxiliary_prompts if prompt.startswith("Select memory records")]
            assert allowed.description in recall_prompt and excluded.description not in recall_prompt
            [first_turn] = conversations.history(entry.id, rebuilt.id)
            assert first_turn["question"] == followup and memory.get(excluded.id).status == "active"
            run(("history", rebuilt.id))
            print("续接请求验证通过，仅带入选中的问答，补充说明和记忆排除已生效。")


if __name__ == "__main__":
    main()
