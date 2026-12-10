# 将仓库技能添加到 pyagent 全局目录

- 类别：功能现状
- 状态：已核实
- 更新日期：2026-12-08

本机 `pyagent` 默认将 `D:\.pyagent` 作为用户数据目录。使用 `--agent-home` 或 `PYAGENT_HOME` 时，全局技能跟随生效的用户数据目录。使用同一用户数据目录的工作区共享全局技能。[用户数据目录解析](../../src/python_agent/infrastructure/agent_home.py#L200) · [技能目录来源](../../src/python_agent/mechanisms/skills.py#L275)

仓库的 `.agents/skills` 中有 39 个技能，放在 `engineering`、`productivity`、`misc` 和 `in-progress` 四个分类下。全局扫描支持多级分类，可以将这四个分类目录原样复制到 `D:\.pyagent\skills`。例如 `D:\.pyagent\skills\productivity\grilling\SKILL.md` 加载为 `global:grilling`。更新代码后重新启动 pyagent，已有新版会话可用 `/skills reload` 重扫，再用 `/skills list` 查看条目。[扫描实现](../../src/python_agent/mechanisms/skills.py#L179) · [会话命令](../mechanisms/skills.md#会话命令)

已保留原分类，将 `engineering` 的 20 个、`productivity` 的 7 个、`misc` 的 4 个、`in-progress` 的 8 个技能复制到本机 `D:\.pyagent\skills`。逐个核对了 111 个文件的相对路径和 SHA-256 哈希。使用默认全局目录运行 `/skills list`，项目工作区和独立临时工作区都列出相同的 39 个 `global:` 条目，均已启用，且无全局扫描问题。通过技能加载入口逐个读取正文，39 份都与源文件一致。验证全程离线，各技能的实际工作流程未逐个执行。

`src/python_agent/builtin_skills` 存放随程序包提供的 `agent-builder`、`code-review`、`mcp-builder` 和 `pdf`。内置技能使用 `builtin:<名称>` 引用，在没有启用的同名项目或全局技能时成为默认版本。[打包配置](../../pyproject.toml#L33) · [技能来源和顺序](../mechanisms/skills.md)
