"""在隔离工作区演示技能命令、按需加载及版本刷新。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.session import AgentSession

from ._support import FakeModel, tool_response


def write_skill(path, description, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: review\ndescription: {description}\n---\n{body}\n", encoding="utf-8")


def main():
    with TemporaryDirectory(prefix="agent-skills-") as directory:
        root = Path(directory)
        project, home = root / "project", AgentHome(root / "agent-home")
        manifest = project / ".pyagent" / "skills" / "review" / "SKILL.md"
        global_manifest = home.root / "skills" / "engineering" / "quality" / "review" / "SKILL.md"
        write_skill(manifest, "项目代码审阅", "先阅读，再验证。")
        write_skill(global_manifest, "通用代码审阅", "先确定改动范围。")
        reference = global_manifest.parent / "references" / "checklist.md"
        reference.parent.mkdir()
        reference.write_text("报告审阅所用的验证证据。\n", encoding="utf-8")
        model = FakeModel([
            tool_response("load_skill", {"name": "review"}, "old"), "已读取项目技能。",
            tool_response("load_skill", {"name": "review"}, "updated"),
            tool_response("load_skill", {"name": "global:review", "path": "references/checklist.md"}, "reference"),
            "已重读项目技能及全局引用。",
        ])
        settings = Settings(project, model="offline", enable_memory=False)
        with AgentSession(settings, model=model, storage=WorkspaceStorage(home, project)) as session:
            print(session.submit("/skills list").text)
            print(session.submit("查看当前工作区审阅技能").text)
            write_skill(manifest, "项目代码审阅", "先阅读，再核对新版验证步骤。")
            reload_result = session.submit("/skills reload").text
            print(reload_result)
            assert "更新：project:review" in reload_result
            print(session.submit("使用更新后的审阅步骤并读取全局引用").text)
            assert "Re-read SKILL.md before use." in model.calls[2]["system"]
            assert "新版验证步骤" in str(model.calls[-1]["messages"])
            assert "报告审阅所用的验证证据" in str(model.calls[-1]["messages"])
            print(session.submit("/skills disable project:review").text)
            listing = session.submit("/skills list").text
            print(listing)
            assert "global:review · 已启用 · 默认" in listing


if __name__ == "__main__":
    main()
