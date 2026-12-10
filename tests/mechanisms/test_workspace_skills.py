import json
import os
from pathlib import Path
from shutil import copytree
import subprocess
import sys

import pytest

from python_agent.infrastructure.agent_home import AgentHome, StorageError, WorkspaceStorage
from python_agent.mechanisms import skill_preferences
from python_agent.mechanisms.skills import SkillCatalog, SkillDefaultChange


def _skill(root: Path, name: str, body: str) -> Path:
    manifest = root / name / "SKILL.md"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(f"---\nname: {name}\ndescription: help for {name}\n---\n{body}\n", encoding="utf-8")
    return manifest


def _reference(manifest: Path, relative: str, text: str) -> Path:
    reference = manifest.parent / "references" / relative
    reference.parent.mkdir(parents=True, exist_ok=True)
    reference.write_text(text, encoding="utf-8")
    return reference


@pytest.fixture
def paths(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    home = AgentHome(tmp_path / "home")
    return workspace, tmp_path / "builtin", WorkspaceStorage(home, workspace)


def _catalog(paths):
    return SkillCatalog.for_workspace(*paths)


def test_distributed_skill_catalog_and_optional_pdf_installation(paths):
    workspace, _, storage = paths
    repo = Path(__file__).resolve().parents[2]
    builtin = repo / "src" / "python_agent" / "builtin_skills"
    optional_pdf = repo / "optional_skills" / "pdf"

    catalog = SkillCatalog.for_workspace(workspace, builtin, storage)
    entries = {entry.qualified_name for entry in catalog.entries() if entry.enabled and entry.is_default}
    assert {"builtin:agent-builder", "builtin:code-review", "builtin:mcp-builder", "builtin:verify-change"} <= entries
    assert "builtin:pdf" not in {entry.qualified_name for entry in catalog.entries()}
    reference = "references/minimal-agent.md"
    assert catalog.load("builtin:agent-builder", reference) == (
        builtin / "agent-builder" / reference
    ).read_text(encoding="utf-8")

    copytree(optional_pdf, storage.home.root / "skills" / "pdf")
    assert catalog.reload().added == ("global:pdf",)
    assert catalog.load("global:pdf") == (optional_pdf / "SKILL.md").read_text(encoding="utf-8")


def test_project_global_builtin_precedence_and_explicit_loading(paths):
    workspace, builtin, storage = paths
    _skill(workspace / ".pyagent" / "skills", "review", "modern body")
    _skill(workspace / "skills", "review", "legacy body")
    _skill(workspace / "skills", "legacy-only", "legacy-only body")
    _skill(storage.home.root / "skills", "review", "global body")
    _skill(builtin, "review", "builtin body")

    skills = _catalog(paths)
    review = [item for item in skills.entries() if item.name == "review"]
    assert [(item.qualified_name, item.enabled, item.is_default) for item in review] == [
        ("project:review", True, True), ("global:review", True, False), ("builtin:review", True, False),
    ]
    assert "modern body" in skills.load("review")
    assert "modern body" in skills.load("project:review")
    assert "global body" in skills.load("global:review")
    assert "builtin body" in skills.load("builtin:review")
    assert "legacy-only body" in skills.load("project:legacy-only")
    assert all(item.qualified_name in skills.catalog() for item in review)
    assert "modern body" not in skills.catalog()

    assert skills.disable("project:review")
    assert "global body" in skills.load("review")
    assert "global body" in skills.records["review"]["content"]
    assert "disabled" in skills.load("project:review")
    assert any(item.is_default for item in skills.entries() if item.qualified_name == "global:review")
    assert skills.disable("global:review")
    assert "builtin body" in skills.load("review")


def test_preferences_remain_local_and_reads_do_not_register_workspaces(paths):
    workspace, builtin, storage = paths
    other_workspace = workspace.with_name("other")
    other_workspace.mkdir()
    other_storage = WorkspaceStorage(storage.home, other_workspace)
    _skill(workspace / "skills", "only-a", "private to workspace A")
    _skill(other_workspace / "skills", "only-b", "private to workspace B")
    _skill(storage.home.root / "skills" / "engineering" / "review", "shared", "global body")

    first = _catalog(paths)
    other = SkillCatalog.for_workspace(other_workspace, builtin, other_storage)
    assert "private to workspace A" in first.load("only-a")
    assert "Skill not found" in first.load("only-b")
    assert "private to workspace B" in other.load("only-b")
    assert "Skill not found" in other.load("only-a")
    assert "global body" in first.load("shared")
    assert "global body" in other.load("shared")
    assert not (storage.home.root / "workspaces.json").exists()
    assert not first.enable("global:shared")
    assert not storage.home.entries()

    assert first.disable("global:shared")
    assert not first.disable("global:shared")
    reopened = _catalog(paths)
    assert "disabled" in reopened.load("global:shared")
    assert "global body" in other.load("shared")
    assert "global body" in SkillCatalog.for_workspace(other_workspace, builtin, other_storage).load("shared")
    assert [entry.root for entry in storage.home.entries()] == [workspace]
    config = storage.home.directory(storage.workspace_entry()) / "skill-preferences.json"
    assert json.loads(config.read_text(encoding="utf-8")) == {"schema_version": 1, "disabled": ["global:shared"]}
    assert reopened.enable("global:shared")
    assert not reopened.enable("global:shared")
    assert "global body" in _catalog(paths).load("shared")


def test_global_groups_stop_at_skill_directories_and_preserve_other_sources(paths):
    workspace, builtin, storage = paths
    root = storage.home.root / "skills"
    shared = _skill(root / "engineering" / "review", "shared", "global body")
    _reference(shared, "nested/guide.md", "global reference")
    _skill(shared.parent / "examples", "embedded", "example skill")
    _skill(workspace / ".pyagent" / "skills" / "group", "nested-project", "nested project skill")
    _skill(builtin / "group", "nested-builtin", "nested builtin skill")

    skills = _catalog(paths)

    assert [entry.qualified_name for entry in skills.entries()] == ["global:shared"]
    assert "global body" in skills.load("global:shared")
    assert skills.load("global:shared", "references/nested/guide.md") == "global reference"


def test_duplicate_global_skills_prefer_shallower_then_sorted_paths(paths):
    _, _, storage = paths
    root = storage.home.root / "skills"
    _skill(root / "a-group" / "inner", "review", "too deep")
    earliest_group = _skill(root / "b-group", "review", "first group")
    _skill(root / "c-group", "review", "second group")
    flat = _skill(root, "review", "flat version")

    skills = _catalog(paths)
    assert "flat version" in skills.load("global:review")
    assert any(str(earliest_group) in issue and str(flat) in issue for issue in skills.issues)

    flat.unlink()
    assert skills.reload().changed == ("global:review",)
    assert "first group" in skills.load("global:review")


def test_global_groups_reject_nested_directory_links_without_hiding_siblings(paths, tmp_path):
    _, _, storage = paths
    group = storage.home.root / "skills" / "group"
    _skill(group / "nested", "valid", "available skill")
    _skill(tmp_path / "outside", "external", "outside the global root")
    alias = group / "alias"
    try:
        alias.symlink_to(tmp_path / "outside", target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Creating symlinks is unavailable: {exc}")

    skills = _catalog(paths)

    assert [entry.qualified_name for entry in skills.entries()] == ["global:valid"]
    assert any(issue.startswith("[global]") and str(alias) in issue for issue in skills.issues)


def test_programmatic_use_has_in_memory_preferences_and_no_global_source(paths, monkeypatch):
    workspace, builtin, storage = paths
    monkeypatch.setenv("PYAGENT_HOME", str(storage.home.root))
    _skill(storage.home.root / "skills", "secret", "outside the selected sources")
    _skill(builtin, "review", "builtin body")
    _skill(workspace / "skills", "review", "project body")
    skills = SkillCatalog.for_workspace(workspace, builtin)
    assert "Skill not found" in skills.load("global:secret")
    with pytest.raises(ValueError, match="source-qualified"):
        skills.disable("review")
    with pytest.raises(ValueError, match="Skill not found"):
        skills.enable("global:review")
    assert skills.disable("project:review")
    assert not skills.disable("project:review")
    assert "builtin body" in skills.load("review")
    assert "project body" in SkillCatalog.for_workspace(workspace, builtin).load("review")
    assert not storage.home.entries()


@pytest.mark.parametrize("home_subdir", [".pyagent", "."])
def test_same_project_and_global_path_is_listed_once(paths, home_subdir):
    workspace, builtin, _ = paths
    home = AgentHome(workspace / home_subdir)
    _skill(home.root / "skills", "shared", "overlapping body")
    distinct_root = workspace / ("skills" if home_subdir == ".pyagent" else ".pyagent/skills")
    _skill(distinct_root, "other", "distinct body")

    skills = SkillCatalog.for_workspace(workspace, builtin, WorkspaceStorage(home, workspace))
    expected = ["project:other", "global:shared"] if home_subdir == ".pyagent" else ["global:shared"]
    assert [item.qualified_name for item in skills.entries()] == expected
    assert "overlapping body" in skills.load("shared")
    assert "Skill not found" in skills.load("project:shared")
    assert len(skills.notices) == 1 and "global" in skills.notices[0]
    assert skills.reload().notices == skills.notices


def test_unsafe_global_alias_does_not_hide_the_regular_project_source(paths):
    workspace, builtin, storage = paths
    project_home = workspace / ".pyagent"
    _skill(project_home / "skills", "shared", "project skill remains available")
    try:
        storage.home.root.symlink_to(project_home, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Creating symlinks is unavailable: {exc}")

    skills = _catalog(paths)
    assert [entry.qualified_name for entry in skills.entries()] == ["project:shared"]
    assert not skills.notices
    assert any(issue.startswith("[global]") for issue in skills.issues)
    assert "project skill remains available" in skills.load("shared")
    assert "Skill not found" in skills.load("global:shared")


@pytest.mark.parametrize("alias", [".pyagent", "skills"])
def test_unsafe_project_alias_is_reported_separately_from_the_global_source(paths, alias):
    workspace, _, storage = paths
    global_root = storage.home.root / "skills"
    _skill(global_root, "shared", "global skill remains available")
    target = storage.home.root if alias == ".pyagent" else global_root
    try:
        (workspace / alias).symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Creating symlinks is unavailable: {exc}")

    skills = _catalog(paths)
    assert [entry.qualified_name for entry in skills.entries()] == ["global:shared"]
    assert not skills.notices
    assert len(skills.issues) == 1 and skills.issues[0].startswith("[project]")
    assert "global skill remains available" in skills.load("global:shared")
    assert "Skill not found" in skills.load("project:shared")


def test_project_references_cannot_discover_nested_agent_home(tmp_path):
    workspace = tmp_path / "project"
    manifest = _skill(workspace / "skills", "review", "project body")
    _reference(manifest, "checklist.md", "ordinary project reference")
    home = AgentHome(manifest.parent / "references" / "central-data")
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    other_storage = WorkspaceStorage(home, other_workspace)
    private_note = other_storage.write_dir("memory") / "private.md"
    private_note.write_text("another workspace's memory", encoding="utf-8")
    private_relative = private_note.relative_to(manifest.parent).as_posix()
    _skill(home.root / "skills", "global-only", "explicit global Skill")
    builtin = home.root / "accidental-builtin-root"
    _skill(builtin, "excluded-builtin", "non-global Skill inside AgentHome")

    skills = SkillCatalog.for_workspace(workspace, builtin, WorkspaceStorage(home, workspace))
    assert [item.qualified_name for item in skills.entries()] == ["project:review", "global:global-only"]
    assert skills.load("review", "references/checklist.md") == "ordinary project reference"
    assert "unavailable" in skills.load("review", private_relative)
    assert "explicit global Skill" in skills.load("global:global-only")

    private_note.write_text("different memory contents", encoding="utf-8")
    assert not skills.reload().changed


@pytest.mark.parametrize("invalid", [
    b"{broken",
    b'{"schema_version":true,"disabled":[]}',
    b'{"schema_version":1,"disabled":["global:review","global:review"]}',
    b'{"schema_version":1,"disabled":["unqualified"]}',
    b'{"schema_version":1,"disabled":[],"disabled":["builtin:review"]}',
])
def test_invalid_persisted_preferences_are_reported_and_preserved(paths, invalid):
    _, builtin, storage = paths
    _skill(builtin, "review", "builtin body")
    skills = _catalog(paths)
    assert skills.disable("builtin:review")
    config = storage.home.directory(storage.workspace_entry()) / "skill-preferences.json"
    config.write_bytes(invalid)

    assert "skill-preferences.json" in skills.reload().issues[-1]
    assert "disabled" in skills.load("builtin:review")
    with pytest.raises(StorageError, match="skill-preferences.json"):
        skills.enable("builtin:review")
    assert config.read_bytes() == invalid
    assert "skill-preferences.json" in _catalog(paths).issues[-1]


def test_concurrent_skill_preferences_are_merged_by_workspace_id(paths):
    workspace, builtin, storage = paths
    names = ["one", "two", "three", "four", "five"]
    for name in names:
        _skill(builtin, name, name)
    script = """
from pathlib import Path
import sys
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms.skills import SkillCatalog

home, workspace, builtin = map(Path, sys.argv[1:4])
catalog = SkillCatalog.for_workspace(workspace, builtin, WorkspaceStorage(AgentHome(home), workspace))
assert catalog.disable(sys.argv[4])
"""
    processes = [subprocess.Popen([sys.executable, "-c", script, str(storage.home.root), str(workspace),
                                   str(builtin), f"builtin:{name}"], stderr=subprocess.PIPE)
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
    assert {entry.qualified_name for entry in _catalog(paths).entries() if not entry.enabled} == {
        f"builtin:{name}" for name in names
    }


def test_failed_preferences_write_keeps_the_catalog_and_persisted_selection(paths, monkeypatch):
    _, builtin, storage = paths
    _skill(builtin, "review", "builtin body")
    skills = _catalog(paths)
    assert skills.disable("builtin:review")
    preferences = storage.home.directory(storage.workspace_entry()) / "skill-preferences.json"
    previous = preferences.read_bytes()

    def fail(_path, _payload):
        raise OSError("simulated write failure")

    monkeypatch.setattr(skill_preferences, "atomic_json", fail)
    with pytest.raises(StorageError, match="skill-preferences.json"):
        skills.enable("builtin:review")
    assert not skills.entries()[0].enabled
    assert preferences.read_bytes() == previous


@pytest.mark.parametrize("invalid", [
    "SKILL.md", "../SKILL.md", "references/../SKILL.md", r"references\..\SKILL.md",
    "references/nested/../../SKILL.md", "/references/valid.md", r"C:\references\valid.md",
    r"\\server\references\valid.md", "references/C:valid.md", "references/code.py",
    "references/hidden.txt\x00", "references", "references//valid.md", "references/./valid.md",
])
def test_reference_paths_resolve_within_the_selected_skill(paths, invalid):
    workspace, _, storage = paths
    project = _skill(workspace / "skills", "review", "project body")
    global_skill = _skill(storage.home.root / "skills", "review", "global body")
    _reference(project, "nested/valid.md", "project ref")
    _reference(global_skill, "nested/valid.md", "global ref")
    _reference(project, "code.py", "must stay unread")
    skills = _catalog(paths)
    tool = skills.tools()[0]
    assert tool.input_schema["required"] == ["name"]
    assert tool.handler(name="review", path="references/nested/valid.md") == "project ref"
    assert tool.handler(name="global:review", path=r"references\nested\valid.md") == "global ref"
    assert "under references/" in tool.handler(name="review", path=invalid)


def test_hardlinks_and_links_added_after_scan_cannot_be_read(paths, tmp_path):
    workspace, _, _ = paths
    manifest = _skill(workspace / "skills", "review", "project body")
    reference = _reference(manifest, "checklist.txt", "initial reference")
    outside = tmp_path / "outside.txt"
    outside.write_text("never expose this", encoding="utf-8")
    os.link(outside, reference.parent / "hardlink.txt")
    skills = _catalog(paths)
    assert any("hardlink.txt" in issue for issue in skills.issues)
    assert "Cannot load" in skills.load("review", "references/hardlink.txt")
    assert skills.load("review", "references/checklist.txt") == "initial reference"

    reference.unlink()
    os.link(outside, reference)
    assert "Cannot load" in skills.load("review", "references/checklist.txt")
    assert "never expose" not in skills.load("review", "references/checklist.txt")


def test_symlinked_skill_directory_manifest_and_reference_are_rejected(paths, tmp_path):
    workspace, _, _ = paths
    root = workspace / "skills"
    outside = _skill(tmp_path / "elsewhere", "external", "never expose this")
    valid = _skill(root, "valid", "within workspace")
    reference = _reference(valid, "ok.txt", "within Skill")
    (root / "linked-manifest").mkdir()
    try:
        (root / "linked-dir").symlink_to(outside.parent, target_is_directory=True)
        (root / "linked-manifest" / "SKILL.md").symlink_to(outside)
        (reference.parent / "linked.md").symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"Creating symlinks is unavailable: {exc}")
    skills = _catalog(paths)
    assert [item.qualified_name for item in skills.entries()] == ["project:valid"]
    assert all(any(name in issue for issue in skills.issues) for name in ("linked-dir", "linked-manifest", "linked.md"))
    assert "Cannot load" in skills.load("valid", "references/linked.md")
    assert skills.load("valid", "references/ok.txt") == "within Skill"


def test_reload_body_and_reference_changes_require_each_view_to_read_manifest(paths):
    workspace, _, _ = paths
    root = workspace / "skills"
    manifest = _skill(root, "review", "old body")
    reference = _reference(manifest, "checklist.txt", "old checklist")
    skills = _catalog(paths)
    worker = skills.view()
    teammate = skills.view()
    assert all("old body" in view.load("review") for view in (skills, worker, teammate))

    reference.write_text("new checklist", encoding="utf-8")
    assert skills.load("review", "references/checklist.txt") == "old checklist"
    assert skills.reload().changed == ("project:review",)
    assert all("Re-read SKILL.md" in view.catalog() for view in (skills, worker, teammate))
    assert worker.load("review", "references/checklist.txt") == "new checklist"
    assert "Re-read SKILL.md" in worker.catalog()
    assert "old body" in worker.load("project:review")
    assert "Re-read SKILL.md" not in worker.catalog()
    assert "Re-read SKILL.md" in skills.catalog()
    assert "Re-read SKILL.md" in teammate.catalog()

    _skill(root, "review", "new body")
    assert skills.reload().changed == ("project:review",)
    assert "Re-read SKILL.md" in worker.catalog()
    assert not skills.reload().changed
    assert "Re-read SKILL.md" in worker.catalog()
    assert "new body" in skills.load("review")
    assert "Re-read SKILL.md" not in skills.catalog()
    assert "Re-read SKILL.md" in worker.catalog()

    reference.unlink()
    assert skills.load("review", "references/checklist.txt") == "new checklist"
    assert skills.reload().changed == ("project:review",)
    assert "unavailable" in skills.load("review", "references/checklist.txt")


def test_reload_added_and_removed_versions_reports_current_fallback(paths):
    workspace, builtin, storage = paths
    project = _skill(workspace / "skills", "review", "project body")
    _skill(workspace / "skills", "only-old", "old body")
    global_skill = _skill(storage.home.root / "skills", "review", "global body")
    _reference(global_skill, "guide.txt", "global guide")
    _skill(builtin, "review", "builtin body")
    skills = _catalog(paths)
    worker = skills.view()
    assert "project body" in skills.load("review")

    project.unlink()
    (workspace / "skills" / "only-old" / "SKILL.md").unlink()
    _skill(builtin, "new", "new body")
    assert "project body" in skills.load("review")
    assert "old body" in skills.load("only-old")
    assert "Skill not found" in skills.load("builtin:new")
    result = skills.reload()
    assert result.added == ("builtin:new",)
    assert result.changed == ()
    assert result.removed == ("project:only-old", "project:review")
    assert result.default_changes == (
        SkillDefaultChange("new", None, "builtin:new"),
        SkillDefaultChange("only-old", "project:only-old", None),
        SkillDefaultChange("review", "project:review", "global:review"),
    )
    assert "project:review was removed. Current default: global:review." in skills.catalog()
    assert "project:only-old was removed. No enabled version" in skills.catalog()
    assert skills.load("review", "references/guide.txt") == "global guide"
    assert "project:review was removed" in skills.catalog()
    assert "builtin body" in skills.load("builtin:review")
    assert "project:review was removed" in skills.catalog()
    assert "global body" in skills.load("review")
    assert "project:review was removed" not in skills.catalog()
    assert "project:review was removed" in worker.catalog()
    assert "project:only-old was removed" in skills.catalog()


def test_reload_detects_project_legacy_fallback_with_identical_content(paths):
    workspace, _, _ = paths
    manifest = _skill(workspace / ".pyagent" / "skills", "review", "same body")
    _skill(workspace / "skills", "review", "same body")
    skills = _catalog(paths)
    assert "same body" in skills.load("review")
    manifest.unlink()
    result = skills.reload()
    assert result.changed == ("project:review",)
    assert not result.default_changes
    assert "Re-read SKILL.md" in skills.catalog()


def test_invalid_source_skill_and_reference_do_not_block_other_items(paths):
    workspace, builtin, storage = paths
    (workspace / "skills").write_text("not a skill directory", encoding="utf-8")
    broken = _skill(workspace / ".pyagent" / "skills", "broken", "invalid text")
    broken.write_bytes(b"\xff")
    yaml = _skill(workspace / ".pyagent" / "skills", "bad-yaml", "invalid yaml")
    yaml.write_text("---\nname: [\n---\n", encoding="utf-8")
    valid = _skill(workspace / ".pyagent" / "skills", "valid", "valid project body")
    _reference(valid, "bad.txt", "invalid reference").write_bytes(b"\xff")
    _reference(valid, "good.md", "valid reference")
    _skill(storage.home.root / "skills", "global-only", "valid global body")
    _skill(builtin, "builtin-only", "valid builtin body")

    skills = _catalog(paths)
    assert len(skills.issues) == 4
    assert any("broken" in issue for issue in skills.issues)
    assert any("bad-yaml" in issue for issue in skills.issues)
    assert any("bad.txt" in issue for issue in skills.issues)
    assert "valid project body" in skills.load("valid")
    assert "valid global body" in skills.load("global-only")
    assert "valid builtin body" in skills.load("builtin-only")
    assert skills.load("valid", "references/good.md") == "valid reference"
    assert "unavailable" in skills.load("valid", "references/bad.txt")
    assert skills.reload().issues == skills.issues


@pytest.mark.parametrize("scalar", ["!!bool maybe", "!!int ''", "!!timestamp invalid"])
def test_invalid_tagged_yaml_keeps_other_skills_available(paths, scalar):
    workspace, builtin, _ = paths
    root = workspace / "skills"
    manifest = _skill(root, "broken", "invalid tagged scalar")
    manifest.write_text(f"---\nname: {scalar}\n---\n# Legacy fallback\n", encoding="utf-8")
    _skill(builtin, "valid", "good builtin body")

    skills = _catalog(paths)
    assert len(skills.issues) == 1
    assert "invalid YAML front matter" in skills.issues[0]
    assert "Skill not found" in skills.load("broken")
    assert "good builtin body" in skills.load("valid")
    assert "Legacy fallback" in SkillCatalog([root]).load("broken")


def test_legacy_constructor_and_scan_keep_unqualified_lookups(tmp_path):
    root = tmp_path / "first"
    secondary = tmp_path / "second"
    _skill(root, "review", "first body")
    _skill(secondary, "review", "second body")
    catalog = SkillCatalog([root])
    assert catalog.catalog() == "- review: help for review"
    assert "first body" in catalog.tools()[0].handler(name="review")
    catalog.scan(secondary)
    assert "second body" in catalog.load("review")
