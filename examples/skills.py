"""技能摘要先进入目录，完整说明在需要时加载。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.mechanisms.skills import SkillCatalog


def main():
    with TemporaryDirectory(prefix="agent-skills-") as directory:
        root = Path(directory)
        manifest = root / "review" / "SKILL.md"
        manifest.parent.mkdir()
        manifest.write_text("---\nname: review\ndescription: 离线代码审阅步骤\n---\n先阅读，再验证，最后报告证据。\n", encoding="utf-8")
        catalog = SkillCatalog([root])
        print(catalog.catalog())
        print(catalog.load("review"))
        assert "先阅读" in catalog.load("review")
        assert len(catalog.tools()) == 1


if __name__ == "__main__":
    main()
