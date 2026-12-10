# Skills（技能）

## 目的

把可复用操作说明保存为 `SKILL.md`。主 Agent、临时子 Agent 和团队队友在系统提示中看到启用的技能摘要，需要时再用 `load_skill` 读取正文或引用。

## 存放位置

| 来源 | `SKILL.md` 位置 |
| --- | --- |
| `project` | `<工作区>/.pyagent/skills/<名称>/SKILL.md`，兼容 `<工作区>/skills/<名称>/SKILL.md` |
| `global` | `<用户数据目录>/skills/` 下的技能目录，可按多级分类。例如 `D:\.pyagent\skills\engineering\code-review\SKILL.md` |
| `builtin` | 程序包的 `builtin_skills/<名称>/SKILL.md` |

全局来源逐层扫描分类目录。遇到 `SKILL.md` 时，将所在目录作为一个技能，后续对其 `references/` 的读取走技能引用入口。项目和内置来源扫描一级子目录。内置技能随程序包分发，新工作区可直接使用。

YAML 元数据中的 `name` 和 `description` 用作技能名称和短描述，缺省时使用技能目录名和正文首行。分类名不参与 `global:<名称>`。全局同名时，层级较浅的版本优先，同层按路径排序，扫描提示会列出冲突条目及实际使用的路径。同名项目技能优先取 `.pyagent/skills/`，本仓库的 Git 规则忽略 `.pyagent/`。项目技能路径与全局技能路径重合时，该目录作为 `global` 加载一次，`/skills list` 会给出说明。通过 Python API 启动时，传入工作区集中存储即可绑定其用户数据目录。未绑定存储的程序会话使用项目和内置来源。

## 会话命令

| 命令 | 行为 |
| --- | --- |
| `/skills list` | 查看来源、启停状态和默认项。 |
| `/skills disable global:code-review` | 为当前工作区停用全局版本。 |
| `/skills enable global:code-review` | 为当前工作区重新启用全局版本。 |
| `/skills reload` | 重扫当前工作区技能，报告新增、更新、移除、默认项变化和扫描问题。 |

不同来源的同名版本可独立启停。默认选择启用的第一个版本，优先级为 `project`、`global`、`builtin`。启停偏好写入用户数据目录的 `workspaces/<工作区ID>/skill-preferences.json`，重开会话时读回。未绑定存储时，偏好存在当前会话内。四条命令均在本地执行，不计入普通聊天轮次或模型用量。

## 读取与刷新

- `load_skill(name="code-review")` 读取启用的默认版本。显式传 `name="global:code-review"` 可选择某个来源。
- `load_skill(name="global:code-review", path="references/checklist.md")` 读取选中版本的相对路径引用。`references/` 中支持 UTF-8 的 Markdown 和纯文本文件。
- 启动、续接和手动刷新时扫描文件。会话内刷新发现正文或可读引用更新后，Agent 在下次模型调用看到重读提示，直到当前执行上下文成功读取新版 `SKILL.md`。刷新期间，团队队友当前请求的工具沿用该请求开始时的技能目录版本。移除和默认切换会提示当前可用版本。已经进入聊天上下文的旧正文保留为历史。
- [`SkillCatalog`](../../src/python_agent/mechanisms/skills.py) 保存来源、偏好和版本快照。主 Agent、每次临时子 Agent 运行、每个团队队友分别记录自己读过的版本。技能位置由启动工作区决定，团队队友和主 Agent 的文件工具仍使用任务分配的 Git worktree（工作树）。

## 随包提供与按需添加

| 名称 | 用途 |
| --- | --- |
| `builtin:agent-builder` | 通过离线 Python 示例走通一次模型请求、工具调用及结果返回。 |
| `builtin:code-review` | 审查指定的代码改动，报告带文件行号、可触发条件和影响的发现。 |
| `builtin:mcp-builder` | 用 `docs_local` 验证 MCP 连接、工具发现和本地文档查询。 |
| `builtin:verify-change` | 验收本次变更。项目有命名检查时读取其回执，否则运行项目已声明的检查命令。 |

PDF 已迁到仓库的 [可选技能目录](../../optional_skills/pdf/SKILL.md)。复制完整的 `optional_skills/pdf` 目录到生效的全局 `skills/`，例如 `D:\.pyagent\skills\pdf`，之后用 `/skills reload` 查找 `global:pdf`。只在当前项目使用时，可复制到工作区的 `.pyagent/skills/pdf`，并用 `project:pdf` 指定。PDF 文件处理使用技能列出的本地工具。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.skills
```

[`skills.py`](../../examples/skills.py) 在系统临时目录准备项目技能和全局技能。示例用模拟模型读取正文和引用，并通过真实会话命令验证刷新及默认项切换。

## 边界

技能内容属于任务参考，工具动作继续经过既有权限流程。技能入口仅读取技能目录内的合规文本，拒绝越界路径和链接。程序通过普通文件工具访问用户数据目录时仍受工作区访问边界约束。
