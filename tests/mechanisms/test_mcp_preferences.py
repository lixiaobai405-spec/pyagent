import json
import os
import subprocess
import sys

import pytest

from python_agent.infrastructure.agent_home import AgentHome, StorageError, WorkspaceStorage
from python_agent.mechanisms.mcp import preferences
from python_agent.mechanisms.mcp.preferences import MCPPreferences, SavedService


@pytest.fixture
def storage(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return WorkspaceStorage(AgentHome(tmp_path / "home"), project)


def test_preferences_belong_to_one_workspace(storage, tmp_path):
    current = MCPPreferences(storage)
    assert current.list() == []
    assert not current.remove("context7")
    assert not storage.home.root.exists()

    current.save("docs_local", r"docs\api")
    current.save("context7")
    reopened = MCPPreferences(WorkspaceStorage(storage.home, storage.workspace))
    assert reopened.list() == [SavedService("docs_local", "docs/api"), SavedService("context7")]
    second = tmp_path / "second"
    second.mkdir()
    assert MCPPreferences(WorkspaceStorage(storage.home, second)).list() == []
    assert len(storage.home.entries()) == 1

    current.save("docs_local", "docs v2")
    assert reopened.list()[0] == SavedService("docs_local", "docs v2")
    assert reopened.remove("context7")
    assert not reopened.remove("context7")
    assert current.list() == [SavedService("docs_local", "docs v2")]
    directory = storage.home.directory(storage.workspace_entry())
    assert json.loads((directory / "extensions.json").read_text(encoding="utf-8")) == {
        "schema_version": 1, "services": [{"name": "docs_local", "directory": "docs v2"}],
    }


@pytest.mark.parametrize(("name", "option"), [
    ("docs", None), ("https://example.invalid", None), ("context7", "credential-example"),
    ("amap_maps", "https://example.invalid/api"), ("docs_local", ""), ("docs_local", "/home/docs"),
    ("docs_local", r"C:\docs"), ("docs_local", r"C:docs"), ("docs_local", r"\\host\docs"),
    ("docs_local", "docs/../../outside"), ("docs_local", r"docs\..\outside"),
    ("docs_local", "docs/.env"), ("docs_local", "docs/credentials"),
    ("docs_local", "docs/https://example.invalid"), ("docs_local", "docs/hidden\x00"),
])
def test_preferences_reject_invalid_names_and_options(storage, name, option):
    with pytest.raises(ValueError):
        MCPPreferences(storage).save(name, option)
    assert not storage.home.root.exists()


@pytest.mark.parametrize("contents", [
    b"{not json",
    b'{"schema_version":true,"services":[]}',
    b'{"schema_version":1,"services":[{"name":"context7","key":"do-not-show"}]}',
    b'{"schema_version":1,"services":[{"name":"context7"},{"name":"context7"}]}',
    b'{"schema_version":1,"services":[{"name":"arbitrary","name":"context7"}]}',
])
def test_corrupt_preferences_are_preserved(storage, contents):
    saved = MCPPreferences(storage)
    saved.save("context7")
    config = storage.home.directory(storage.workspace_entry()) / "extensions.json"
    config.write_bytes(contents)
    for attempt in (saved.list, lambda: saved.save("docs_local"), lambda: saved.remove("context7")):
        with pytest.raises(StorageError, match="extensions.json") as error:
            attempt()
        assert "do-not-show" not in str(error.value)
        assert config.read_bytes() == contents


def test_failed_preferences_write_keeps_previous_selection(storage, monkeypatch):
    saved = MCPPreferences(storage)
    saved.save("docs_local", "docs")

    def fail(_path, _payload):
        raise OSError("simulated write failure")

    monkeypatch.setattr(preferences, "atomic_json", fail)
    with pytest.raises(StorageError, match="extensions.json"):
        saved.save("context7")
    with pytest.raises(StorageError, match="extensions.json"):
        saved.remove("docs_local")
    assert saved.list() == [SavedService("docs_local", "docs")]


def test_concurrent_processes_preserve_each_saved_service(storage):
    script = """
import sys
from pathlib import Path
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.mcp.preferences import MCPPreferences

storage = WorkspaceStorage(AgentHome(Path(sys.argv[1])), Path(sys.argv[2]))
MCPPreferences(storage).save(sys.argv[3])
"""
    names = ("context7", "microsoft_learn", "amap_maps", "ibm_weather", "docs_local")
    processes = [subprocess.Popen([sys.executable, "-c", script, str(storage.home.root),
                                   str(storage.workspace), name], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for name in names]
    try:
        for process in processes:
            _, errors = process.communicate(timeout=20)
            assert process.returncode == 0, os.fsdecode(errors)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
    assert len(storage.home.entries()) == 1
    assert {item.name for item in MCPPreferences(storage).list()} == set(names)
