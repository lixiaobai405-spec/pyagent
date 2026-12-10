from copy import deepcopy
from pathlib import Path
import subprocess

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.mechanisms import project_overview
from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity
from python_agent.mechanisms.project_git import GitRead
from python_agent.session import AgentSession


CHANGE_HEADING = "自上次概览观察到的变化"
OVERVIEW_HEADINGS = ("项目总览", "主要模块与入口", "运行和验证", "当前未提交改动")


def test_project_refresh_is_local_and_only_the_latest_overview_reaches_the_model(make_session, tmp_path):
    session = make_session([response("前一轮"), response("收到新概览")])
    assert session.submit("第一问").text == "前一轮"
    client = session.components.client
    usage = session.components.usage
    prior_usage = usage.records("turn")
    prior_turn = usage.recorder.last_turn_id
    prior_history = deepcopy(session.history)
    session.goal.set_goal("执行既有目标", session.state.total_tokens)
    session.goal.consecutive_blocks = 1
    prior_goal = deepcopy(session.goal.active)

    readme = tmp_path / "README.md"
    readme.write_text("# Old_Overview_Marker\n", encoding="utf-8")
    assert "/project" in session.submit("/help").text
    assert session.submit("/project\twrong-path").text == "用法：/project"
    first = session.submit("/project")
    assert first.status == "status"
    assert all(f"## {heading}" in first.text for heading in OVERVIEW_HEADINGS)
    assert "Old_Overview_Marker" in first.text and CHANGE_HEADING not in first.text

    readme.write_text("# New_Overview_Marker\n", encoding="utf-8")
    refreshed = session.submit("/project")
    assert refreshed.status == "status"
    assert "New_Overview_Marker" in refreshed.text and "Old_Overview_Marker" not in refreshed.text
    assert f"## {CHANGE_HEADING}" in refreshed.text
    assert "资料内容变化 · `README.md`" in refreshed.text
    assert len(client.calls) == 1 and session.history == prior_history
    assert session.state.active_request == "第一问" and session.state.total_tokens == 15
    assert usage.recorder.last_turn_id == prior_turn and usage.records() == prior_usage
    assert session.goal.active == prior_goal and session.goal.consecutive_blocks == 1
    assert session.goal.evaluator.calls == []

    session.submit("/goal clear")
    assert session.submit("继续开发").text == "收到新概览"
    prompt = client.calls[-1]["system"]
    assert "background evidence" in prompt and "reference data" in prompt
    assert prompt.count("New_Overview_Marker") == 1
    assert "Old_Overview_Marker" not in prompt and CHANGE_HEADING not in prompt
    assert "New_Overview_Marker" not in str(client.calls[-1]["messages"])


def test_partial_refresh_replaces_overview_and_total_failure_preserves_only_comparison(make_session, tmp_path, monkeypatch):
    session = make_session([response("降级后"), response("失败后"), response("恢复后")])
    readme = tmp_path / "README.md"
    readme.write_text("# Before_Git_Failure\n", encoding="utf-8")
    assert session.submit("/project").status == "status"
    readme.write_text("# Partial_Overview_Marker\n", encoding="utf-8")

    with monkeypatch.context() as fault:
        fault.setattr(project_overview, "read_git_status",
                      lambda *_: GitRead("unavailable", diagnostic="Git 状态不可用。"))
        partial = session.submit("/project")
        assert partial.status == "status" and "Git 状态不可用" in partial.text
        assert session.submit("检查降级结果").text == "降级后"
        calls = session.components.client.calls
        assert "Partial_Overview_Marker" in calls[-1]["system"]
        assert "Before_Git_Failure" not in calls[-1]["system"]

        original_open = Path.open

        def fail_readme(path, *args, **kwargs):
            if path == readme:
                raise PermissionError("synthetic read failure")
            return original_open(path, *args, **kwargs)

        fault.setattr(Path, "open", fail_readme)
        failed = session.submit("/project")
        assert failed.status == "error" and "项目资料与 Git 状态均未能读取" in failed.reason
        assert len(calls) == 1
        assert session.submit("继续对话").text == "失败后"
        assert "Project overview" not in calls[-1]["system"]

    readme.write_text("# Recovered_Overview_Marker\n", encoding="utf-8")
    recovered = session.submit("/project")
    assert recovered.status == "status" and CHANGE_HEADING in recovered.text
    assert "资料内容变化 · `README.md`" in recovered.text
    assert session.submit("使用恢复后的概览").text == "恢复后"
    assert "Recovered_Overview_Marker" in calls[-1]["system"]
    assert "Partial_Overview_Marker" not in calls[-1]["system"]


def test_compaction_retains_the_active_overview(make_session, tmp_path):
    session = make_session([response("压缩前"), response("历史摘要"), response("压缩后")])
    (tmp_path / "README.md").write_text("# Retained_Overview_Marker\n", encoding="utf-8")
    assert session.submit("/project").status == "status"
    assert session.submit("压缩前的问题").text == "压缩前"
    assert session.submit("/compact").status == "status"
    assert session.submit("压缩后的问题").text == "压缩后"
    initial, summary, later = session.components.client.calls
    assert "Retained_Overview_Marker" in initial["system"]
    assert "Retained_Overview_Marker" not in str(summary)
    assert "Retained_Overview_Marker" in later["system"]
    assert "Retained_Overview_Marker" not in str(later["messages"])


def test_managed_resume_restores_messages_and_starts_without_an_overview(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    readme = project / "README.md"
    readme.write_text("# Prior_Session_Marker\n", encoding="utf-8")
    home = AgentHome(tmp_path / "state")
    entry = home.register(project)
    storage = WorkspaceStorage(home, project)
    store = ConversationStore(home)
    meta = store.create(entry.id, None, ModelIdentity("anthropic", "service", "offline"))
    settings = Settings(project, model="offline", enable_memory=False)

    with store.writer(entry.id, meta.id) as writer:
        first = FakeClient([response("已保存的答复")])
        with AgentSession(settings, client=first, storage=storage, managed_writer=writer) as session:
            assert "Prior_Session_Marker" in session.submit("/project").text
            assert session.submit("已保存的问题").text == "已保存的答复"
            assert "Prior_Session_Marker" in first.calls[0]["system"]
            saved = writer.resume().messages
    assert "Prior_Session_Marker" not in str(saved)

    readme.write_text("# Reopened_Session_Marker\n", encoding="utf-8")
    with store.writer(entry.id, meta.id) as writer:
        later = FakeClient([response("可以继续")])
        with AgentSession(settings, client=later, storage=storage, managed_writer=writer) as session:
            assert session.history == saved
            assert session.submit("继续上次的工作").text == "可以继续"
            assert later.calls[0]["messages"][:len(saved)] == saved
            assert "Project overview" not in later.calls[0]["system"]
            fresh = session.submit("/project")
            assert "Reopened_Session_Marker" in fresh.text and CHANGE_HEADING not in fresh.text
    assert [row["question"] for row in store.history(entry.id, meta.id)] == ["已保存的问题", "继续上次的工作"]


def test_unavailable_directory_invalidates_injection_without_failing_model_calls(make_session, tmp_path, monkeypatch):
    session = make_session([response("首次"), response("目录不可用"), response("目录恢复")])
    (tmp_path / "README.md").write_text("# Valid_Directory_Marker\n", encoding="utf-8")
    worktrees = session.components.worktrees
    original_cwd = worktrees.cwd_for_owner
    checks = []
    directory_available = True

    def track_cwd(owner):
        checks.append(owner)
        if not directory_available:
            raise OSError("synthetic cwd failure")
        return original_cwd(owner)

    monkeypatch.setattr(worktrees, "cwd_for_owner", track_cwd)
    assert session.submit("没有概览").text == "首次" and checks == []
    assert session.submit("/project").status == "status" and checks == ["agent"]

    directory_available = False
    assert session.submit("解析目录失败").text == "目录不可用"
    assert "Project overview" not in session.components.client.calls[-1]["system"]
    failed = session.submit("/project")
    assert failed.status == "error" and "工作目录" in failed.reason
    assert checks == ["agent"] * 3

    directory_available = True
    assert session.submit("目录可用").text == "目录恢复"
    assert checks == ["agent"] * 3
    assert "Project overview" not in session.components.client.calls[-1]["system"]
    assert "比较范围内未观察到变化" in session.submit("/project").text


def test_renamed_workspace_invalidates_the_overview_in_a_managed_session(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    readme = project / "README.md"
    readme.write_text("# Moved_Workspace_Marker\n", encoding="utf-8")
    home = AgentHome(tmp_path / "state")
    entry = home.register(project)
    storage = WorkspaceStorage(home, project)
    store = ConversationStore(home)
    meta = store.create(entry.id, None, ModelIdentity("anthropic", "service", "offline"))
    settings = Settings(project, model="offline", enable_memory=False)
    client = FakeClient([response("原目录已移走"), response("目录已恢复")])

    with store.writer(entry.id, meta.id) as writer:
        with AgentSession(settings, client=client, storage=storage, managed_writer=writer) as session:
            assert "Moved_Workspace_Marker" in session.submit("/project").text
            moved = project.rename(tmp_path / "project-moved")
            assert session.components.worktrees.cwd_for_owner("agent") == storage.workspace
            assert session.submit("项目目录暂时移走").text == "原目录已移走"
            assert "Project overview" not in client.calls[-1]["system"]

            moved.rename(project)
            assert session.submit("目录已经移回").text == "目录已恢复"
            assert "Project overview" not in client.calls[-1]["system"]
            readme.write_text("# Returned_Workspace_Marker\n", encoding="utf-8")
            refreshed = session.submit("/project")
            assert "Returned_Workspace_Marker" in refreshed.text
            assert "资料内容变化 · `README.md`" in refreshed.text


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)


def test_overview_scope_follows_the_same_real_worktree_as_main_file_tools(make_session, tmp_path, monkeypatch):
    _git(tmp_path, "init")
    (tmp_path / "README.md").write_text("# Main_Project_Marker\n", encoding="utf-8")
    _git(tmp_path, "add", "README.md")
    _git(tmp_path, "-c", "user.name=Offline Test", "-c", "user.email=offline@example.invalid",
         "commit", "-m", "baseline")
    session = make_session([
        response(tools=[("read", "read_file", {"path": "README.md"})]), response("工具目录已确认"),
        response("返回主目录"), response("工作树概览"), response("离开工作树"),
    ])
    tasks, worktrees = session.components.tasks, session.components.worktrees
    assert "Main_Project_Marker" in session.submit("/project").text
    task = tasks.create_task("临时工作树验证")
    assert "created" in worktrees.create_worktree("overview-test", task.id)
    assert tasks.claim_task(task.id).startswith("Claimed ")
    checkout = worktrees.cwd_for_owner("agent")
    (checkout / "README.md").write_text("# Active_Worktree_Marker\n", encoding="utf-8")

    assert session.submit("读取当前目录").text == "工具目录已确认"
    calls = session.components.client.calls
    assert all("Project overview" not in call["system"] for call in calls)
    assert "Active_Worktree_Marker" in str(calls[-1]["messages"])

    with monkeypatch.context() as fault:
        def fail_worktree_scan(_self, root):
            assert root == checkout
            raise project_overview.ProjectOverviewError("synthetic worktree scan failure")

        fault.setattr(project_overview.ProjectOverviewReader, "scan", fail_worktree_scan)
        assert session.submit("/project").status == "error"

    tasks.release_owner("agent")
    assert session.submit("返回主目录").text == "返回主目录"
    assert "Project overview" not in calls[-1]["system"]
    assert "比较范围内未观察到变化" in session.submit("/project").text

    assert tasks.claim_task(task.id).startswith("Claimed ")
    overview = session.submit("/project")
    assert "Active_Worktree_Marker" in overview.text and str(checkout) in overview.text
    assert "Main_Project_Marker" not in overview.text and CHANGE_HEADING not in overview.text
    assert session.submit("查看新目录的概览").text == "工作树概览"
    prompt = calls[-1]["system"]
    assert "Active_Worktree_Marker" in prompt
    assert f"Workspace root: {tmp_path.resolve()}" in prompt
    assert "current project tool working directory" in prompt and str(checkout) in prompt

    assert tasks.complete_task(task.id).startswith("Completed ")
    assert tasks.release_completed_assignment("agent")
    assert session.submit("回到主目录").text == "离开工作树"
    assert "Project overview" not in calls[-1]["system"]
    assert CHANGE_HEADING not in session.submit("/project").text
