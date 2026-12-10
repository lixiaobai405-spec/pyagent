import os
import shutil
import subprocess

import pytest

from conftest import response
from python_agent.infrastructure.workspace import Workspace
from python_agent.tools.repo_map import RepoMap


def write(root, path, content):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_repo_map_is_read_only_and_returns_read_file_paths(tmp_path):
    write(tmp_path, "src/config.py", '"""Read project settings."""\n\nclass Settings:\n'
          '    async def load(self):\n        """Load a user configuration."""\n        return None\n')
    write(tmp_path, "src/broken.py", "def bad(:\n")
    write(tmp_path, "src/other.txt", "not Python")
    write(tmp_path, "tests/test_config.py", "def test_config(): pass\n")
    mapper = RepoMap(Workspace(tmp_path))
    before = sorted((item.relative_to(tmp_path), item.stat().st_mtime_ns) for item in tmp_path.rglob("*"))

    assert "tests/test_config.py" in mapper.build()
    result = mapper.build("src")
    assert "src/config.py\n  Read project settings." in result
    assert "L3 class Settings" in result and "L4 async def Settings.load — Load a user configuration." in result
    assert "src/broken.py\n  (definitions unavailable)" in result
    assert "tests/test_config.py" not in result and "other.txt" not in result
    assert sorted((item.relative_to(tmp_path), item.stat().st_mtime_ns) for item in tmp_path.rglob("*")) == before


@pytest.mark.skipif(not shutil.which("git"), reason="Git ignore integration requires Git")
def test_git_ignored_untracked_and_default_exclusions(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True)
    write(tmp_path, ".gitignore", "generated/\n")
    write(tmp_path, "src/.gitignore", "local_*.py\n")
    write(tmp_path, "src/config.py", "def included(): pass\n")
    write(tmp_path, "src/untracked.py", "def draft(): pass\n")
    write(tmp_path, "src/local_generated.py", "def hidden_local(): pass\n")
    write(tmp_path, "generated/generated.py", "def hidden_generated(): pass\n")
    write(tmp_path, ".venv/lib.py", "def hidden_lib(): pass\n")
    write(tmp_path, "src/credentials.py", "def hidden_credential(): pass\n")
    write(tmp_path, ".env", "SYNTHETIC_SECRET=example\n")
    subprocess.run(["git", "add", "--", "src/config.py"], cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent"))
    result = RepoMap(Workspace(tmp_path)).build()
    assert "src/config.py" in result and "src/untracked.py" in result
    for name in ("local_generated", "hidden_generated", "hidden_lib", "credentials", "SYNTHETIC_SECRET"):
        assert name not in result
    assert "no Python source files" in RepoMap(Workspace(tmp_path)).build("generated")


def test_scope_and_output_budget(tmp_path):
    write(tmp_path, "outside.py", "def outside(): pass\n")
    root = tmp_path / "src"
    for i in range(30):
        write(root, f"module_{i:02}.py", f"def example_{i}(): pass\n")
    mapper = RepoMap(Workspace(tmp_path), lambda: root)
    result = mapper.build(max_chars=256)
    assert len(result) <= 256 and "map limited" in result and "module_00.py" in result
    assert "outside.py" not in mapper.build() and "src/module_00.py" not in result
    for path in ("../", str(root), "missing", "module_00.py"):
        with pytest.raises(ValueError):
            mapper.build(path)
    for max_chars in (False, 255, 12001, "1000"):
        with pytest.raises(ValueError, match="max_chars"):
            mapper.build(max_chars=max_chars)


@pytest.mark.parametrize("git_repo", [False, True])
def test_small_map_keeps_shallow_files_before_deeper_directories(tmp_path, git_repo):
    if git_repo:
        if not shutil.which("git"):
            pytest.skip("Git is unavailable")
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True)
    write(tmp_path, "src/aaa_nested/deep/sample.py", "def deep(): pass\n")
    write(tmp_path, "src/b_nested/look.py", "def look(): pass\n")
    write(tmp_path, "src/config.py", "def load(): pass\n")
    result = RepoMap(Workspace(tmp_path)).build("src", max_chars=256)
    assert result.index("src/config.py") < result.index("src/b_nested/look.py") < result.index("src/aaa_nested/deep/sample.py")


def test_repo_map_skips_links_without_reading_their_targets(tmp_path):
    root = tmp_path / "workspace"
    target = write(tmp_path, "outside/hidden.py", "def neighboring_code(): pass\n")
    root.mkdir()
    try:
        (root / "linked.py").symlink_to(target)
        (root / "linked_directory").symlink_to(target.parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip(f"File links unavailable on {os.name}")
    mapper = RepoMap(Workspace(root))
    assert "no Python source files" in mapper.build()
    with pytest.raises(ValueError):
        mapper.build("linked_directory")


def test_agent_can_use_repo_map_without_an_indexing_model_call(make_session, tmp_path):
    write(tmp_path, "src/config.py", "def load_settings(): pass\n")
    session = make_session([
        response(tools=[("map", "repo_map", {"path": "src", "max_chars": 600})]),
        response("Located config.py"),
    ])
    assert session.submit("Find the config loader").text == "Located config.py"
    calls = session.components.client.calls
    assert len(calls) == 2
    assert any(tool["name"] == "repo_map" for tool in calls[0]["tools"])
    tool_result = next(block for message in calls[1]["messages"] if isinstance(message["content"], list)
                       for block in message["content"] if block["type"] == "tool_result")
    assert tool_result["tool_use_id"] == "map"
    assert "src/config.py\n  L1 def load_settings" in tool_result["content"]
