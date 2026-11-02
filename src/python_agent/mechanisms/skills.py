"""技能目录只暴露摘要，完整说明在 load_skill 时加载。"""

import yaml
from ..tools.base import Tool, object_schema


def parse_frontmatter(text):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    closing = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if closing is None:
        return {}, text
    try:
        meta = yaml.safe_load("".join(lines[1:closing])) or {}
    except yaml.YAMLError:
        meta = {}
    return meta if isinstance(meta, dict) else {}, "".join(lines[closing + 1:]).strip()


class SkillCatalog:
    def __init__(self, directories=()):
        self.records = {}
        for directory in directories:
            self.scan(directory)

    def scan(self, root):
        if not root.is_dir():
            return
        for manifest in sorted(root.glob("*/SKILL.md")):
            if not manifest.resolve().is_relative_to(root.resolve()):
                continue
            raw = manifest.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(raw)
            name = meta.get("name")
            name = name.strip() if isinstance(name, str) and name.strip() else manifest.parent.name
            description = meta.get("description")
            description = description.strip() if isinstance(description, str) else body.split("\n", 1)[0].lstrip("#").strip()
            self.records[name] = {"name": name, "description": description, "content": raw}

    def catalog(self):
        return "\n".join(f"- {r['name']}: {r['description']}" for r in self.records.values()) or "(no skills found)"

    def load(self, name):
        record = self.records.get(name)
        return record["content"] if record else f"Skill not found: {name}. Available: {', '.join(self.records) or '(none)'}"

    def tools(self):
        return [Tool("load_skill", "Load a skill's full instructions.", object_schema({"name": {"type": "string"}}, ["name"]), self.load)]
