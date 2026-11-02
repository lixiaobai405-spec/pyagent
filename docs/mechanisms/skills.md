# Skills（技能）

## 目的

把可复用操作说明保存为 `SKILL.md`，先给模型短目录，需要时再加载全文，降低常驻上下文成本。

## 实际入口

[`mechanisms/skills.py`](../../src/python_agent/mechanisms/skills.py)：`parse_frontmatter()` 解析 YAML 元数据，`SkillCatalog.scan()` 扫描，`catalog()` 返回摘要，`load()` 返回原文，`tools()` 暴露 `load_skill`。

## 数据流

目录列表 → 扫描每个目录下一层的 `*/SKILL.md` → 提取 `name/description` → 放入名称注册表 → 系统提示使用目录 → `load_skill(name)` 按需返回全文。后扫描的同名技能覆盖前者；项目组装可先扫描内置目录，再扫描工作区技能目录。

## Python 学习点

`Path.glob()` 定位文件；`yaml.safe_load()` 解析数据；字典覆盖实现来源优先级。元数据缺失时用目录名与正文首行兜底，说明配置解析应考虑缺省值。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.skills
```

[`skills.py`](../../examples/skills.py) 在临时目录创建技能，打印目录和按需加载的全文，不访问用户技能目录。

## 边界

此组件加载文字，不自动执行技能目录里的脚本，也没有为脚本建立权限隔离。技能内容属于任务参考，不能覆盖宿主策略或代替用户授权。当前只扫描目录下一层，不递归发现任意深度技能。
