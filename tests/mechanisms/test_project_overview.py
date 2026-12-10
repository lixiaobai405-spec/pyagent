import os
import shutil
import subprocess

import pytest

from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.project_git import GitRead, GitSnapshot, parse_git_status, read_git_status
from python_agent.mechanisms import project_overview
from python_agent.mechanisms.project_overview import ProjectOverviewError, ProjectOverviewReader, compare_overviews


@pytest.fixture
def git_repo(tmp_path):
    git = shutil.which("git")
    if git is None:
        pytest.skip("Git is unavailable")
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
    root = tmp_path / "repo"
    root.mkdir()

    def run(*args):
        return subprocess.run(
            [git, "-c", "user.name=Overview Test", "-c", "user.email=overview@example.invalid", *args],
            cwd=root, env=env, capture_output=True, check=True,
        ).stdout

    run("init", "-q", "--initial-branch=main", "--template=")
    return root, run


def write_project_file(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_git_status_keeps_index_and_worktree_status():
    raw = (
        b"# branch.oid 1234567890123456789012345678901234567890\0"
        b"# branch.head main\0"
        b"1 MM N... 100644 100644 100644 abc def services/api/main.py\0"
        b"u UU N... 100644 100644 100644 100644 abc def abc services/api/merge conflict.py\0"
        b"? services/api/test draft.py\0"
        b"? services/api-client/outside.py\0"
    )

    snapshot = parse_git_status(raw, prefix="services/api/")

    assert snapshot.branch == "main"
    assert snapshot.head == "1234567890123456789012345678901234567890"
    assert snapshot.paths == {
        "main.py": ("M", "M"), "merge conflict.py": ("U", "U"), "test draft.py": ("?", "?"),
    }


@pytest.mark.parametrize(
    ("raw", "branch", "head"),
    [
        (b"# branch.oid (initial)\0# branch.head main\0", "main", None),
        (b"# branch.oid " + b"a" * 64 + b"\0# branch.head (detached)\0", None, "a" * 64),
    ],
)
def test_git_status_reads_unborn_and_detached_metadata(raw, branch, head):
    snapshot = parse_git_status(raw, prefix="")

    assert (snapshot.branch, snapshot.head, snapshot.paths, snapshot.truncated) == (branch, head, {}, False)


def test_git_status_reports_scope_dual_states_and_deleted_directory(git_repo, monkeypatch):
    root, git = git_repo
    write_project_file(root, ".gitignore", "ignored/\n")
    mixed = write_project_file(root, "services/api/main.py", "initial\n")
    modified = write_project_file(root, "services/api/unstaged.py", "initial\n")
    deleted = write_project_file(root, "services/api/old/disappearing.py", "initial\n")
    git("add", "--all")
    git("commit", "-qm", "Initial fixture")
    head = git("rev-parse", "HEAD").decode().strip()
    git("config", "status.relativePaths", "true")
    mixed.write_text("staged change\n", encoding="utf-8")
    write_project_file(root, "services/api/staged.py", "new staged file\n")
    git("add", "--", "services/api/main.py", "services/api/staged.py")
    mixed.write_text("later unstaged edit\n", encoding="utf-8")
    modified.write_text("only unstaged change\n", encoding="utf-8")
    deleted.unlink()
    deleted.parent.rmdir()
    write_project_file(root, "services/api/新稿 draft.py", "untracked\n")
    write_project_file(root, "services/api-client/outside.py", "sibling scope\n")
    write_project_file(root, "services/api/ignored/ignored.py", "ignored\n")
    index = root / ".git" / "index"
    before = (index.read_bytes(), index.stat().st_mtime_ns)
    monkeypatch.setenv("GIT_DIR", str(root / "wrong-git-dir"))
    monkeypatch.setenv("GIT_WORK_TREE", str(root / "wrong-worktree"))

    result = read_git_status(mixed.parent, Workspace(root))

    assert result.state == "ok"
    assert (result.snapshot.branch, result.snapshot.head) == ("main", head)
    assert result.snapshot.paths == {
        "main.py": ("M", "M"), "old/disappearing.py": (".", "D"), "staged.py": ("A", "."),
        "unstaged.py": (".", "M"), "新稿 draft.py": ("?", "?"),
    }
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before


def test_git_status_filters_hidden_generated_central_and_sensitive_paths(git_repo):
    root, git = git_repo
    write_project_file(root, "README.md", "public\n")
    write_project_file(root, ".env", "SYNTHETIC=placeholder\n")
    write_project_file(root, "config/credentials.json", "{}\n")
    write_project_file(root, "config/certificate.pem", "placeholder\n")
    write_project_file(root, "config/api_key.json", "{}\n")
    write_project_file(root, "config/token.json", "{}\n")
    write_project_file(root, "config/id_ed25519", "placeholder\n")
    write_project_file(root, "central/data.json", "{}\n")
    write_project_file(root, "node_modules/dependency.js", "generated\n")
    write_project_file(root, "build/output.py", "generated\n")
    git("add", "--", "config/credentials.json", "central/data.json")

    result = read_git_status(root, Workspace(root, excluded_root=root / "central"))

    assert result.state == "ok"
    assert result.snapshot.branch == "main" and result.snapshot.head is None
    assert result.snapshot.paths == {"README.md": ("?", "?")}


def test_git_status_skips_outside_links(git_repo, tmp_path):
    root, _ = git_repo
    target = write_project_file(tmp_path, "outside/file.py", "external\n")
    write_project_file(root, "project.py", "public\n")
    try:
        (root / "link.py").symlink_to(target)
        (root / "link-directory").symlink_to(target.parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip(f"File links unavailable on {os.name}")

    result = read_git_status(root, Workspace(root))

    assert result.state == "ok"
    assert result.snapshot.paths == {"project.py": ("?", "?")}


def test_git_status_reads_detached_head(git_repo):
    root, git = git_repo
    write_project_file(root, "README.md", "public\n")
    git("add", "--all")
    git("commit", "-qm", "Initial fixture")
    head = git("rev-parse", "HEAD").decode().strip()
    git("checkout", "-q", "--detach", "HEAD")

    result = read_git_status(root, Workspace(root))

    assert result.state == "ok"
    assert result.snapshot.branch is None and result.snapshot.head == head
    assert result.snapshot.paths == {}


def test_git_status_observes_submodule_commit_without_scanning_its_worktree(git_repo):
    root, git = git_repo
    root.joinpath("nested").mkdir()
    git("-C", "nested", "init", "-q", "--initial-branch=main", "--template=")
    item = write_project_file(root, "nested/file.py", "initial\n")
    git("-C", "nested", "add", "--all")
    git("-C", "nested", "commit", "-qm", "Nested fixture")
    write_project_file(root, ".gitmodules", '[submodule "nested"]\n\tpath = nested\n\turl = ./unused\n\tignore = none\n')
    git("add", "--", ".gitmodules", "nested")
    git("commit", "-qm", "Record nested Gitlink")
    item.write_text("nested change\n", encoding="utf-8")
    workspace = Workspace(root)

    dirty_submodule = read_git_status(root, workspace)

    git("-C", "nested", "commit", "-qam", "Move nested HEAD")
    moved_gitlink = read_git_status(root, workspace)

    assert dirty_submodule.state == moved_gitlink.state == "ok"
    assert dirty_submodule.snapshot.paths == {}
    assert moved_gitlink.snapshot.paths == {"nested": (".", "M")}


def test_git_status_retains_index_deletion_with_untracked_copy(git_repo):
    root, git = git_repo
    write_project_file(root, "keep-copy.py", "old file\n")
    git("add", "--", "keep-copy.py")
    git("commit", "-qm", "Initial fixture")
    git("rm", "--cached", "--", "keep-copy.py")

    result = read_git_status(root, Workspace(root))

    assert result.state == "ok"
    assert result.snapshot.paths == {"keep-copy.py": ("D", "?")}


def test_git_status_rejects_redirection_to_a_different_worktree(git_repo, tmp_path):
    root, git = git_repo
    other = tmp_path / "elsewhere"
    write_project_file(other, "file.py", "outside\n")
    git("config", "core.worktree", str(other))

    result = read_git_status(root, Workspace(root))

    assert result.state == "unavailable" and result.snapshot is None
    assert result.diagnostic and "elsewhere" not in result.diagnostic


@pytest.mark.parametrize("driver_type", ["clean", "process"])
def test_git_status_does_not_execute_worktree_content_filters(git_repo, driver_type):
    root, git = git_repo
    subdir = root / "module dir"
    write_project_file(root, ".gitattributes", '"module dir/*.dat" filter=overview-test\n')
    asset = write_project_file(subdir, "asset.dat", "original\n")
    staged = write_project_file(subdir, "staged.dat", "original\n")
    regular = write_project_file(subdir, "public.py", "original\n")
    git("add", "--all")
    git("commit", "-qm", "Initial fixture")
    staged.write_text("known staged content\n", encoding="utf-8")
    git("add", "--", "module dir/staged.dat")
    git("config", f"filter.overview-test.{driver_type}", "echo started > filter-marker")
    git("config", "filter.overview-test.required", "true")
    asset.write_text("modified\n", encoding="utf-8")
    staged.write_text("further worktree edit\n", encoding="utf-8")
    regular.write_text("modified regular file\n", encoding="utf-8")

    result = read_git_status(subdir, Workspace(root))

    assert result.state == "ok" and result.snapshot.truncated
    assert result.snapshot.paths == {"public.py": (".", "M"), "staged.dat": ("M", ".")}
    assert result.diagnostic and "filter-marker" not in result.diagnostic
    assert not (root / "filter-marker").exists() and not (subdir / "filter-marker").exists()


def test_git_status_rejects_empty_filter_driver_names(git_repo):
    root, git = git_repo
    git("config", "filter..clean", "unused-command")

    result = read_git_status(root, Workspace(root))

    assert result.state == "unavailable" and result.snapshot is None
    assert result.diagnostic and "unused-command" not in result.diagnostic


@pytest.mark.skipif(not shutil.which("git"), reason="Non-repository probe requires Git")
def test_git_status_distinguishes_non_repository(tmp_path):
    result = read_git_status(tmp_path, Workspace(tmp_path))

    assert result.state == "not_git" and result.snapshot is None


@pytest.mark.parametrize(("failure", "git_marker", "state"), [
    (FileNotFoundError("private-config-location"), False, "not_git"),
    (FileNotFoundError("private-config-location"), True, "unavailable"),
    (subprocess.TimeoutExpired("private-config-location", 1), False, "unavailable"),
])
def test_git_status_diagnostics_exclude_subprocess_errors(tmp_path, monkeypatch, failure, git_marker, state):
    if git_marker:
        (tmp_path / ".git").mkdir()
    root = tmp_path / "child"
    root.mkdir()

    def unavailable(*args, **kwargs):
        raise failure

    monkeypatch.setattr(subprocess, "run", unavailable)

    result = read_git_status(root, Workspace(root))

    assert result.state == state and result.snapshot is None
    if result.diagnostic:
        assert "private-config-location" not in result.diagnostic


def test_git_status_marks_bounded_paths_as_incomplete():
    raw = b"# branch.oid (initial)\0# branch.head main\0" + b"".join(
        f"? file{index:04}.py\0".encode() for index in range(700)
    )

    snapshot = parse_git_status(raw, prefix="")

    assert snapshot.branch == "main" and snapshot.head is None
    assert snapshot.truncated and "file0000.py" in snapshot.paths and "file0699.py" not in snapshot.paths


def test_git_status_marks_non_displayable_paths_as_incomplete():
    raw = b"# branch.oid (initial)\0# branch.head main\0? ordinary.py\0? control\nline.py\0"

    snapshot = parse_git_status(raw, prefix="")

    assert snapshot.paths == {"ordinary.py": ("?", "?")}
    assert snapshot.truncated


def test_git_status_keeps_available_paths_when_git_warns(git_repo, monkeypatch):
    root, _ = git_repo
    write_project_file(root, "public.py", "public\n")
    run_git = subprocess.run

    def run_with_warning(args, **kwargs):
        process = run_git(args, **kwargs)
        if "status" in args:
            process.stderr = b"warning: failed to inspect private-config-location\n"
        return process

    monkeypatch.setattr(subprocess, "run", run_with_warning)

    result = read_git_status(root, Workspace(root))

    assert result.state == "ok" and result.snapshot.truncated
    assert result.snapshot.paths == {"public.py": ("?", "?")}
    assert result.diagnostic and "private-config-location" not in result.diagnostic


def test_overview_reads_bounded_multimodule_evidence(tmp_path):
    write_project_file(tmp_path, "README.md", "# Example suite\nTools for local data.\nSee [Worker](components/worker/).\n")
    write_project_file(tmp_path, "AGENTS.md", "## Development\n```powershell\npytest -q\n```\n")
    write_project_file(
        tmp_path, "apps/web/package.json",
        '{"name":"web","main":"index.js","scripts":{"dev":"vite","test":"vitest --auth DO_NOT_SHOW_SCRIPT_BODY"}}',
    )
    write_project_file(tmp_path, "services/api/pyproject.toml", '[project]\nname = "api"\n[project.scripts]\nserve = "api:main"\n')
    write_project_file(tmp_path, "services/api/api.py", 'def main():\n    """Start the API."""\n')
    write_project_file(tmp_path, "components/worker/go.mod", "module worker\ngo 1.25\n")
    write_project_file(tmp_path, ".env", "API_KEY=DO_NOT_READ_1\n")
    write_project_file(tmp_path, "packages/internal/README.md", "# DO_NOT_READ_2\n")
    write_project_file(tmp_path, "services/api/README.md", "# API\nAPI_KEY=DO_NOT_DISPLAY_3\n")
    workspace = Workspace(tmp_path, excluded_root=tmp_path / "packages/internal")

    overview = ProjectOverviewReader(workspace).scan(tmp_path)

    assert overview.root == tmp_path.resolve() and overview.scanned_at.tzinfo is not None
    for item in ("项目总览", "主要模块与入口", "运行和验证", "当前未提交改动", "Example suite", "README.md",
                 "AGENTS.md", "pytest -q", "apps/web/package.json", "index.js", "scripts.test", "npm run test",
                 "services/api/pyproject.toml", "api:main", "services/api/api.py", "L1 def main",
                 "components/worker/go.mod", "非 Git"):
        assert item in overview.text
    assert "DO_NOT_" not in overview.text
    assert 0 < len(overview.text) <= 6_000
    assert {item.path for item in overview.observations if item.digest} >= {"README.md", "AGENTS.md"}


def test_overview_compares_same_length_doc_edits_and_confirmed_missing_paths(tmp_path):
    readme = write_project_file(tmp_path, "README.md", "# Example\nPurpose: before\n")
    note = write_project_file(tmp_path, "apps/web/README.md", "# Web component\n")
    reader = ProjectOverviewReader(Workspace(tmp_path))
    before = reader.scan(tmp_path)
    readme.write_text("# Example\nPurpose: after!\n", encoding="utf-8")
    note.unlink()
    note.parent.rmdir()
    write_project_file(tmp_path, "AGENTS.md", "# Run locally\n")
    after = reader.scan(tmp_path)

    assert "after!" in after.text
    changes = compare_overviews(before, after)
    assert any("README.md" in line and "内容" in line for line in changes)
    assert any("apps/web/README.md" in line and "移除" in line for line in changes)
    assert any("AGENTS.md" in line and "新增" in line for line in changes)


def test_overview_follows_documented_top_level_module_and_confirms_missing_reference(tmp_path):
    write_project_file(tmp_path, "README.md", "# Suite\nSee [backend](backend/). The worker is in `components/worker/`.\n")
    backend = write_project_file(tmp_path, "backend/package.json", '{"scripts":{"test":"node --test"}}')
    worker = write_project_file(tmp_path, "components/worker/go.mod", "module worker\n")
    reader = ProjectOverviewReader(Workspace(tmp_path))
    before = reader.scan(tmp_path)
    assert "backend/package.json" in before.text and "npm run test" in before.text
    assert "components/worker/go.mod" in before.text
    worker.unlink()
    worker.parent.rmdir()

    changes = compare_overviews(before, reader.scan(tmp_path))

    assert any("components/worker/go.mod" in line and "移除" in line for line in changes)
    assert backend.is_file()


def test_overview_retains_partial_sources_and_separates_missing_from_unreadable(tmp_path, monkeypatch):
    readme = write_project_file(tmp_path, "README.md", "# Project\n")
    write_project_file(tmp_path, "AGENTS.md", "# Developer guide\n")
    reader = ProjectOverviewReader(Workspace(tmp_path))
    before = reader.scan(tmp_path)
    open_file = type(readme).open

    def failing_open(path, *args, **kwargs):
        if path == readme:
            raise PermissionError("private error details")
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(type(readme), "open", failing_open)
    after = reader.scan(tmp_path)

    assert "Developer guide" in after.text and "README.md" in after.text and "读取失败" in after.text
    assert "private error details" not in after.text
    assert any(item.path == "README.md" and item.availability == "unavailable" for item in after.observations)
    changes = compare_overviews(before, after)
    assert any("README.md" in line and "比较" in line for line in changes)
    assert all("移除" not in line for line in changes)
    with pytest.raises(ProjectOverviewError):
        reader.scan(readme)
    with pytest.raises(ProjectOverviewError):
        reader.scan(tmp_path / "missing")


def test_overview_raises_when_attempted_sources_and_git_are_all_unavailable(tmp_path, monkeypatch):
    (tmp_path / "README.md").write_bytes(b"\xff\x00")
    monkeypatch.setattr(project_overview, "read_git_status", lambda *_: GitRead("unavailable"))
    reader = ProjectOverviewReader(Workspace(tmp_path))

    with pytest.raises(ProjectOverviewError, match="项目资料与 Git 状态均未能读取"):
        reader.scan(tmp_path)

    write_project_file(tmp_path, "AGENTS.md", "# Recoverable guide\n")
    overview = reader.scan(tmp_path)
    assert "Recoverable guide" in overview.text and "Git 状态不可用" in overview.text


def test_overview_reports_source_limit_and_preserves_git_section(tmp_path):
    write_project_file(tmp_path, "README.md", "# Oversized marker\n" + "m" * (64 * 1024))
    for index in range(20):
        write_project_file(tmp_path, f"apps/service-{index:02}/README.md", f"# Service {index}\n")

    overview = ProjectOverviewReader(Workspace(tmp_path)).scan(tmp_path)

    assert "64 KiB" in overview.text and "Oversized marker" not in overview.text
    assert any(item.availability == "omitted" for item in overview.observations)
    assert sum(item.digest is not None for item in overview.observations) <= 16
    assert 0 < len(overview.text) <= 6_000 and "当前未提交改动" in overview.text


def test_overview_ignores_long_non_command_paths_in_documentation(tmp_path):
    path = "/".join(["segment"] * 32 + ["entry.txt"])
    command = r".\.venv\Scripts\python.exe -m pytest -q"
    write_project_file(tmp_path, "README.md", f"# Example\n{path}\n```powershell\n{command}\n```\n")

    overview = ProjectOverviewReader(Workspace(tmp_path)).scan(tmp_path)

    assert path in overview.text
    assert command in overview.text.split("## 运行和验证", 1)[1]


def test_overview_skips_outside_links_and_restricts_subdirectory_scope(tmp_path):
    outside = write_project_file(tmp_path, "README.md", "# OUTSIDE_MARKER\n")
    inside = write_project_file(tmp_path, "app/AGENTS.md", "# Inside\n")
    try:
        (inside.parent / "README.md").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip(f"File links unavailable on {os.name}")
    overview = ProjectOverviewReader(Workspace(tmp_path)).scan(inside.parent)

    assert "Inside" in overview.text and "OUTSIDE_MARKER" not in overview.text
    assert any(item.path == "README.md" and item.availability == "blocked" for item in overview.observations)


def test_overview_rechecks_python_source_identity_after_discovery(tmp_path, monkeypatch):
    root = tmp_path / "project"
    source = write_project_file(root, "main.py", "def original_entry(): pass\n")
    outside = write_project_file(tmp_path, "external.py", "def external_entry_must_stay_hidden(): pass\n")
    replacement = root / ".replacement"
    try:
        replacement.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip(f"File links unavailable on {os.name}")
    original_read = project_overview._OverviewRepoMap._read_source
    original_open = type(source).open

    def replace_before_read(repo_map, file):
        replacement.replace(source)
        return original_read(repo_map, file)

    def reject_link_open(path, *args, **kwargs):
        assert path != source or not path.is_symlink(), "overview opened a swapped link"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(project_overview._OverviewRepoMap, "_read_source", replace_before_read)
    monkeypatch.setattr(type(source), "open", reject_link_open)

    overview = ProjectOverviewReader(Workspace(root)).scan(root)

    assert "main.py" in overview.text and "部分 Python 定义无法读取" in overview.text
    assert "external_entry_must_stay_hidden" not in overview.text


def test_overview_compares_git_status_without_fingerprinting_ordinary_source(git_repo):
    root, git = git_repo
    source = write_project_file(root, "app.js", "original\n")
    git("add", "--all")
    git("commit", "-qm", "Initial fixture")
    source.write_text("change one\n", encoding="utf-8")
    reader = ProjectOverviewReader(Workspace(root))
    dirty = reader.scan(root)
    source.write_text("change two\n", encoding="utf-8")
    edited_again = reader.scan(root)
    git("commit", "-qam", "Update source")
    clean = reader.scan(root)

    assert "app.js" in dirty.text and "未暂存" in dirty.text
    assert compare_overviews(dirty, edited_again) == ("比较范围内未观察到变化。",)
    assert "工作树干净" in clean.text and "app.js" not in clean.text
    changes = compare_overviews(edited_again, clean)
    assert any("HEAD" in line and "更新" in line for line in changes)
    assert any("app.js" in line for line in changes)


def test_overview_partial_git_does_not_claim_dirty_paths_disappeared(tmp_path, monkeypatch):
    first = GitRead("ok", GitSnapshot("main", "a" * 40, {"keep.py": ("M", "M"), "old.py": (".", "M")}))
    second = GitRead("ok", GitSnapshot("main", "a" * 40, {"keep.py": ("A", ".")}, truncated=True), "部分 Git 路径缺失。")
    results = iter((first, second))
    monkeypatch.setattr(project_overview, "read_git_status", lambda *_: next(results))
    reader = ProjectOverviewReader(Workspace(tmp_path))
    previous, current = reader.scan(tmp_path), reader.scan(tmp_path)

    assert "部分 Git 路径缺失" in current.text and "工作树干净" not in current.text
    changes = compare_overviews(previous, current)
    assert any("keep.py" in line and "已暂存" in line for line in changes)
    assert not any("old.py" in line or ("keep.py" in line and "未暂存" in line) for line in changes)
    assert any("比较" in line and "Git" in line for line in changes)
