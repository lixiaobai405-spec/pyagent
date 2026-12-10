import json
from pathlib import Path
import subprocess
import sys

import pytest

from python_agent.infrastructure import agent_home
from python_agent.infrastructure.agent_home import AgentHome, StorageError, WorkspaceStorage, resolve_agent_home


def test_resolution_uses_process_then_checkout_then_portable_default(tmp_path, monkeypatch):
    source = tmp_path / "checkout"
    source.mkdir()
    (source / "pyproject.toml").touch()
    pointer = source / ".pyagent-path"
    pointer.write_text("local-state\n", encoding="utf-8-sig")
    monkeypatch.setattr(agent_home, "SOURCE_ROOT", source)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "profile"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".pyagent-path").write_text("wrong-state", encoding="utf-8")

    environ = {"PYAGENT_HOME": str(tmp_path / "process-state")}
    assert resolve_agent_home(tmp_path / "argument-state", environ).root == tmp_path / "argument-state"
    assert resolve_agent_home(None, environ).root == tmp_path / "process-state"
    assert resolve_agent_home(None, {}).root == source / "local-state"
    pointer.unlink()
    assert resolve_agent_home(None, {}).root == tmp_path / "profile" / ".pyagent"
    assert sorted(path.name for path in tmp_path.iterdir()) == [".pyagent-path", "checkout"]


def test_registry_is_read_only_until_first_write_and_keeps_stable_ids(tmp_path):
    root = tmp_path / "home"
    first_root, second_root = tmp_path / "one" / "project", tmp_path / "two" / "project"
    first_root.mkdir(parents=True)
    second_root.mkdir(parents=True)
    home = AgentHome(root)
    storage = WorkspaceStorage(home, first_root)
    assert home.lookup(first_root) is None and home.entries() == []
    assert storage.workspace_entry() is None and storage.read_dir("traces") is None
    with pytest.raises(StorageError, match="未知"):
        storage.write_dir("../escape")
    assert not root.exists()

    trace_dir = storage.write_dir("traces")
    first = home.lookup(first_root)
    assert first.root == first_root.resolve()
    assert AgentHome(root).register(first_root / ".." / "project") == first
    assert home.by_id(first.id) == first
    assert trace_dir == root / "workspaces" / first.id / "state" / "traces"
    assert trace_dir.is_dir()
    second = home.register(second_root)
    assert first.id != second.id
    assert home.rename(first.id, "共用名称").id == first.id
    home.rename(second.id, "共用名称")
    first_root.rmdir()
    assert {entry.name for entry in home.entries()} == {"共用名称"}
    assert home.directory(home.by_id(first.id)) == trace_dir.parent.parent
    assert not home.directory(second).exists()


def test_registry_rejects_invalid_content_without_replacing_it(tmp_path):
    home = AgentHome(tmp_path / "home")
    home.root.mkdir()
    for payload in ("{incomplete", json.dumps({"schema_version": 1, "workspaces": [
        {"id": "invalid", "root": str(tmp_path)},
    ]}), json.dumps({"schema_version": 1, "workspaces": [
        {"id": "a" * 32, "root": str(tmp_path)}, {"id": "b" * 32, "root": str(tmp_path)},
    ]})):
        home.registry_path.write_text(payload, encoding="utf-8")
        with pytest.raises(StorageError, match="workspaces.json"):
            home.lookup(tmp_path)
        with pytest.raises(StorageError, match="workspaces.json"):
            home.register(tmp_path)
        assert home.registry_path.read_text(encoding="utf-8") == payload
    with pytest.raises(StorageError, match="ID"):
        home.by_id("../escape")


def test_linked_managed_paths_are_rejected(tmp_path):
    home = AgentHome(tmp_path / "home")
    storage = WorkspaceStorage(home, tmp_path)
    managed = home.directory(home.register(tmp_path))
    managed.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (managed / "state").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory links are unavailable")
    with pytest.raises(StorageError, match="链接"):
        storage.read_dir("memory")
    with pytest.raises(StorageError, match="链接"):
        storage.write_dir("memory")
    assert not list(outside.iterdir())


def test_concurrent_registrations_preserve_both_roots_and_reuse_the_same_id(tmp_path):
    home = AgentHome(tmp_path / "home")
    roots = [tmp_path / "first", tmp_path / "second"]
    for root in roots:
        root.mkdir()
    signal = tmp_path / "start"
    source = (
        "from pathlib import Path\n"
        "from python_agent.infrastructure.agent_home import AgentHome\n"
        "import sys, time\n"
        "while not Path(sys.argv[3]).exists(): time.sleep(0.01)\n"
        "print(AgentHome(Path(sys.argv[1])).register(Path(sys.argv[2])).id)\n"
    )
    children = [subprocess.Popen([sys.executable, "-c", source, str(home.root), str(root), str(signal)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for root in [roots[0], roots[1], roots[0]]]
    try:
        signal.touch()
        observed = []
        for child in children:
            output, errors = child.communicate(timeout=15)
            assert child.returncode == 0, errors
            observed.append(output.strip())
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)
    recorded = {entry.root: entry.id for entry in home.entries()}
    assert observed[0] == observed[2] == recorded[roots[0].resolve()]
    assert observed[1] == recorded[roots[1].resolve()] != observed[0]
    assert len(recorded) == 2
