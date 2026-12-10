# 选择 Python Agent 开发讨论技能

- 类别：架构与开发方向
- 状态：已核实（技能清单与加载路径）
- 更新日期：2026-12-07

还拿不准优先做什么、已有候选方向时，从 `grilling` 开始，让模型先查项目现状，再提问、比较收益和成本，给出推荐。只想在对话里讨论时可直接用 `grilling`，或者用调用它的 `grill-me`。想在讨论中同步整理术语表和架构决策记录时用 `grill-with-docs`。模块职责或接口拿不准时加 `codebase-design`。需要实验证据时选 `prototype`，需要查官方实现或接口时选 `research`。跨多轮的大型规划、需要拆成决策票据时再用 `wayfinder`。

已查阅项目 `.agents/skills` 下相应的 SKILL.md。当前 pyagent 的项目技能扫描入口是 `.pyagent/skills` 和 `skills`，扫描使用直接子目录。可运行 `/skills list` 核对当前终端的可用项。若这些技能只有 `.agents/skills` 副本，可以要求模型读取具体 SKILL.md 文件并按其流程讨论。没有移动、安装或启用技能，本次未运行 pyagent。
