# pyagent 运行框架改进方案

- 类别：功能改进
- 状态：审批前参数校验、工作区只读搜索与单轮记忆复用已验收，`rg` 优化延后
- 更新日期：2026-12-07
- 依据：[Petclinic 主人搜索实测排查](2026-12-06-owner-search-agent-diagnosis.md)

复盘中的 18 次 Shell 审批累计等待约 601 秒，4 次参数不匹配在审批后才报错，20 次主模型推进伴随 20 次记忆检索。方案按「审批前参数校验 → 工作区只读搜索 → 单轮记忆复用」实施，每项独立验收。需求理解、上下文摘要质量和重复探索另有成因，验收时分别观察。

## 工作区只读搜索

在现有文件工具中加入 `search_text`。示例 `search_text(query="findByLastNameStartingWith", path="src", include="*.java")`。`query` 为非空单行字面文本，默认区分大小写。`path` 默认当前工具工作目录，支持该目录内的文件或子目录。`include` 可选，按文件名筛选。每条命中返回相对路径、从 1 开始的行号和匹配行片段，模型可接着用 `read_file` 查看附近代码。已有 `glob` 继续用于找文件名。[现有文件工具](../../src/python_agent/tools/files.py#L104)

- `path` 只接受相对路径，在解析之前拒绝绝对路径、UNC（网络共享路径）和 `..` 路径段。在枚举目录和打开文件前沿用 `Workspace.resolve` 的实际工具工作目录及用户数据目录边界。跳过符号链接、Windows 目录联接、特殊文件、二进制文件、真实 `.env`、已知凭据文件和构建产物。Git 工作区可沿用 `repo_map` 的固定参数 Git 枚举思路，包含已跟踪文件与尚未跟踪且未被忽略的文件，再应用上述排除。普通目录走有界遍历。搜索参数只控制匹配和筛选，不拼接为命令。此工具沿用本地文件读取路径，免交互审批也留有执行追踪。[路径边界](../../src/python_agent/infrastructure/workspace.py#L22) · [Git 文件枚举](../../src/python_agent/tools/repo_map.py#L44)
- 首版建议默认最多 50 条结果，最多可请求 200 条，总输出最多 12,000 字符。候选数量、单文件大小和累计读入量也要设上限，达到任一上限时明确说明「搜索范围或返回内容已截断」。结果区分「完整扫描后无匹配」「扫描受限」「输入路径无效」，便于模型判断要缩小目录还是修正参数。输出仅包含任务所需的片段，追踪沿用脱敏和体积限制。
- **验收**：在临时 Git 仓库验证 UTF-8 文本、行号、未提交文件、被忽略文件、零结果及扫描截断。用真实工作目录下的外链和 Windows 目录联接验证边界，包括显式指定禁止路径和在递归时遇到禁止路径。用模拟模型从 CLI 正常入口发起上例，能找到 Petclinic 对应的控制器和仓库接口，用 `read_file` 接读，整条查找链路的 Shell 进程数和审批次数均为 `0`。

现有 Shell 规则可在本会话记住同一工作目录下的完整命令，换搜索词或路径时需要重新匹配规则。若开放一类 Shell 搜索免审批，就要检查完整命令及其参数，判断命令组合、输出重定向和路径是否超出只读范围。`search_text` 让宿主固定搜索行为，模型只提供搜索词、目录和文件筛选条件。这样可以统一校验路径和限额，也能为 Windows 和其他平台提供一致的行号及片段格式。[Shell 审批规则](../../src/python_agent/mechanisms/permissions.py#L76)

### 首版搜索后端

首版用 Python 标准库完成有界的字面匹配。Git 仓库沿用 `repo_map` 的候选枚举方式，由 `git ls-files` 列出已跟踪文件和尚未跟踪且未被 Git 忽略的文件，再由宿主筛选允许读取的路径、逐行匹配、限制扫描量并统一输出。普通目录使用有界遍历。这复用现有实现经验，并让 `search_text` 随现有 Python 安装可用。2026-12-06 的只读核对中，Git 在 Petclinic 的 `src` 下列出 107 个文件，其中 50 个是 Java 文件。当前 Codex 执行环境能找到随 Codex 安装的 `rg.exe`，pyagent 的项目配置未把 `rg` 声明为运行前提。本次复盘的主要等待发生在模型调用和审批，尚未对两种搜索后端做等条件测速。[现有项目依赖](../../pyproject.toml) · [候选枚举与有限读取](../../src/python_agent/tools/repo_map.py#L135)

`rg` 在大目录递归扫描时有性能优势，也提供忽略规则和二进制文件过滤。若实际追踪发现扫描耗时明显，可以在相同候选范围、匹配语义和返回预算下对比，再决定是否接入。接入时由宿主固定可执行文件与参数，将搜索词作为字面参数传入，统一工作目录、用户数据目录、路径链接与输出边界，再解析为与首版一致的结果。Python 和 `rg` 两套后端意味着还要共同验证忽略规则、编码、结果截断及缺少 `rg` 时的行为。[ripgrep 官方说明](https://github.com/BurntSushi/ripgrep#ripgrep-rg)

## 审批前参数校验

在 `ToolExecutor` 中先查注册表，再根据工具注册时声明的参数约定检查对象、必填项、类型和允许的字段名。校验通过才进入现有的 Shell 绑定、权限审批、执行前钩子和实际分派。首版让 `bash` 与 `search_text` 显式启用严格校验，并在提供给模型的 schema（参数结构）中标明拒绝额外字段。`bash` 的参数是必填字符串 `command`、可选布尔值 `run_in_background`。`description` 和 `workdir` 返回明确错误，告诉模型可用字段。校验不做类型转换，也不移除未知字段后继续执行。[现有执行顺序](../../src/python_agent/tools/executor.py#L22) · [Shell 参数](../../src/python_agent/tools/shell.py#L253)

错误仍绑定原工具调用 ID 返回给模型。追踪沿用工具失败状态，用简洁原因说明校验失败，不写入原始参数值。MCP 工具继续走其注册的参数契约和原授权流程。宿主保留现有的对象检查和动态注册检查，逐个核对其他内置工具的调用约定后再扩大严格校验范围。[工具结果配对](../../src/python_agent/core/loop.py#L26) · [MCP 动态注册](../../src/python_agent/mechanisms/mcp/adapter.py#L87)

- **验收**：分别提交额外字段、缺少 `command`、`command` 为数字、`run_in_background` 为字符串的调用。断言每次都收到原调用 ID 对应的参数错误，且无审批事件、无钩子、无命令进程、无后台任务。随后让模拟模型提交合法参数，验证按现有模式正常审批、拒绝、执行和回传退出码。补验合法后台调用、同一批中的有效工具结果以及 MCP 的现有动态分派。

## 单轮记忆复用

沿用术语表里的「执行轮次」。一次用户输入可以在同一执行轮次内推进多次主模型，续接会话、新用户输入和独立通知轮次各有独立的召回状态。[术语表](../../GLOSSARY.md) · [执行轮次入口](../../src/python_agent/core/session.py#L117)

- 第一次构建主模型提示时，使用冻结的本轮用户请求、近期真实用户输入和当时可用的工作区记忆做一次召回。输入预算优先保留本轮请求。只保存候选与选中记录的身份及版本，旧记录兼容现有文件名与版本。即使选中为空，或模型失败后走关键词回退，也标记本轮选择已经完成。工具结果、待办提醒和上下文压缩产生的文本不触发重新选择。提示组装仍逐次刷新其他动态内容。[提示构建](../../src/python_agent/core/prompts.py#L23) · [召回和关键词回退](../../src/python_agent/mechanisms/memory/retrieval.py#L19)
- 每次准备发送主模型请求时，按当前工作区与会话排除项复核记忆身份、版本和启用状态。发现已编辑、停用、删除或排除的旧条目后，将其从本轮后续提示的记忆目录与正文移除。已发出的模型请求仍保留当时的内容。新增、修改后的版本和恢复的条目从下一轮重新选取。独立的定时任务使用本次任务文本；当前工作中混入新任务时暂停该轮的记忆召回。复用状态随执行结束或中断释放，关闭记忆时跳过读库和辅助请求。[版本复核](../../src/python_agent/mechanisms/memory/retrieval.py#L91) · [轮次与事件](../../src/python_agent/core/loop.py)
- **验收**：同一轮让模拟模型推进 20 次，强制穿插工具回复、待办提醒与一次压缩，追踪中 `memory_retrieval` 次数为 `1`；关闭记忆、缺少候选时为 `0`。模拟空选择和异常回退，仍最多一次。两次主请求之间修改、停用、删除或排除已选记忆，下一请求的目录和正文不再含旧条目，次数仍为 `1`；下一独立轮次能重新选择新版本。补验另一工作区、续接会话和独立通知均不会带入上一轮选择。

## 整体验收

在临时工作区用模拟模型重放本次的关键步骤。首次发送多余字段，收到错误后只读搜索并查看命中片段，之后推进多次主模型。用追踪与用量账本断言「纯搜索审批 `0` 次」「无效参数审批与执行均 `0` 次」「稳定轮次记忆检索从随主模型次数增长收敛到 `1` 次」。这个 `1` 指召回逻辑调用一次，实际服务商适配器的底层重试继续按真实请求计量。耗时验收先看请求数和审批次数，真实 MiMo 延迟和 Petclinic 搜索业务正确性另行验收。

## 已确认的首版决定

2026-12-06 用户确认 Q1–Q3 均采用推荐方案，并确认 `search_text` 的首版后端选型。

| 决策 | 确认结果 |
| --- | --- |
| Q1 · 只读搜索的范围 | `search_text` 首版提供工作目录内的字面搜索，可按目录和文件名收窄，符合边界的查询免交互审批并保留追踪。正则表达式和工作区外路径留待有实际需求时再讨论。 |
| Q1 补充 · 搜索后端 | 使用 Python 标准库完成字面匹配。Git 仓库沿用 `git ls-files` 枚举候选文件，由宿主校验每个候选路径并限制扫描量。 |
| Q2 · 严格校验的范围 | 首版只对 `bash` 和 `search_text` 启用审批前严格参数校验。其他内置工具逐个核对调用约定和兼容性后再扩展。 |
| Q3 · 记忆变更何时可见 | 每个执行轮次最多做一次逻辑选择。发现条目停用、删除、修改或被会话排除时，从后续提示的记忆目录和正文移除旧条目。新增或修改后的版本下一轮参与选择。 |

## 第一阶段执行清单

- [x] 在 `tools/base.py` 增加工具级参数校验，在 `tools/executor.py` 将校验放在 Shell 绑定、权限检查、钩子和后台派发之前。
- [x] 在 `tools/shell.py` 对真实 `bash` 启用校验，在 `tools/search.py` 定义并验证 `search_text` 的严格参数契约。后续扫描器接入时复用同一工具入口。
- [x] 用项目 `.venv` 验证无效调用没有审批和副作用、合法调用保持原行为、工具结果仍与调用 ID 配对。记录验收结果和 `rg` 后续优化方向。

## 第一阶段验收结果

2026-12-06 完成。`bash` 已走正式注册和执行入口。严格校验使用工具声明的字段，拒绝缺失必填项、类型错误和额外字段。执行器在前置操作之前返回可修正的错误。校验失败的追踪保留工具编号、失败状态和原因摘要，原始参数值不进入该步骤的终端追踪。`search_text` 的契约通过同一执行器和模拟扫描处理器验收，覆盖绝对路径、盘符路径、UNC 路径和 `..` 路径段。实际扫描、解析后的路径边界验收和正式注册属于下一阶段。[工具执行器](../../src/python_agent/tools/executor.py#L19) · [搜索参数契约](../../src/python_agent/tools/search.py#L15)

模拟模型回放了同一批次先传多余的 `workdir`，再发合法命令的情形。改动前两次都触发审批。改动后只有合法命令请求审批并成功退出，校验失败和成功结果都与原调用 ID 配对。定向回归覆盖无效前后台调用、搜索参数边界、合法 Shell、追踪、上下文压缩、动态 MCP 路由及审批模式。[批次回放](../../tests/integration/test_terminal_trace.py) · [参数用例](../../tests/tools/test_input_validation.py)

定向测试 **85 项通过**，离线示例 `python -m examples.tool_use` 通过。使用项目 `.venv` 和临时测试目录，模型响应由测试提供。真实 MiMo 和 Petclinic 的搜索实测留到只读搜索接入后。

```powershell
.\.venv\Scripts\python.exe -m pytest -q `
    tests/tools/test_input_validation.py tests/tools/test_tools.py `
    tests/integration/test_terminal_trace.py tests/integration/test_session.py tests/core/test_loop.py `
    tests/integration/test_local_mcp.py::test_timeout_reaps_stuck_process_and_agent_continues `
    tests/integration/test_external_mcp.py::test_learn_refreshes_schema_and_traces_calls `
    tests/integration/test_session_cli.py::test_permissions_menu_switches_locally_and_resume_resets
.\.venv\Scripts\python.exe -m examples.tool_use
```

## 第二阶段验收结果

2026-12-06 已在正式工具注册入口接入 `search_text`。Git 仓库用 `git ls-files` 枚举已跟踪文件及未被忽略的新文件，Python 校验候选路径并逐行做字面匹配。普通目录走局部遍历。每轮最多检查 4,096 个候选、单文件读取最多 1 MiB、累计读取最多 32 MiB，结果默认 50 条、最多 200 条，总输出最多 12,000 字符。达到扫描或输出上限时会提示缩小范围。[搜索实现](../../src/python_agent/tools/search.py) · [Git 候选枚举](../../src/python_agent/tools/source_paths.py) · [工具注册](../../src/python_agent/bootstrap.py#L126)

使用项目 `.venv`、临时 Agent Home 和模拟模型，从正式 `AgentSession` 在 Petclinic 工作区提交 `search_text(query="findByLastNameStartingWith", path="src", include="*.java")`。返回 **4 个文件中的 14 条命中**。逐条回读实际源码验证行号，代表结果如下。

| 文件 | 核对行号 |
| --- | ---: |
| `src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java` | 145 |
| `src/main/java/org/springframework/samples/petclinic/owner/OwnerRepository.java` | 45 |

该轮只调用一次 `search_text`。终端追踪含工具开始和完成记录，`approval` 与 Shell `process_start` 事件均为 **0**。候选枚举由工具直接调用 Git，Petclinic 的 Git 状态前后一致。此次验收用模拟模型发起真实工具调用，覆盖的是本地搜索执行链路。

定向测试 **64 项通过**，离线示例通过。覆盖 Git 忽略规则、当前工具目录、链接与受保护路径、二进制文件、输出限额、参数校验和审批追踪。[测试入口](../../tests/tools/test_search_text.py)

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/tools/test_search_text.py tests/tools/test_repo_map.py `
    tests/tools/test_input_validation.py tests/tools/test_tools.py tests/integration/test_terminal_trace.py
.\.venv\Scripts\python.exe -m examples.tool_use
```

## 第三阶段验收结果

2026-12-06 接入单轮记忆复用。`AgentLoop.run` 持有一份当轮的召回状态。第一次构建提示时冻结选中的文件名和候选版本，之后用最新的工作区快照和会话排除项复核。检测到修改、停用、删除或排除时，旧条目退出后续提示的摘要目录与正文，本轮内再次恢复也等到下一轮参与选择。主模型重试使用同一份召回选择并重新复核，工具结果和上下文压缩保持现有流程。[提示组装](../../src/python_agent/core/prompts.py) · [版本交集](../../src/python_agent/mechanisms/memory/retrieval.py#L86)

定向测试 **99 项通过**，离线示例 `python -m examples.memory` 通过。测试通过正式会话入口和模拟模型核对请求追踪与用量账本。带工具调用、待办提醒和上下文压缩的一轮共 20 次主模型请求，有候选时仅 1 次召回选择，包含空选择和异常后的关键词回退；无候选时为 0 次。另验证了轮内修改、停用、删除、排除及撤销排除，主模型重试，工作区隔离，已保存会话续接以及独立定时任务。未调用真实 MiMo。[定向用例](../../tests/integration/test_memory_prompt.py#L221)

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_memory_prompt.py tests/core/test_loop.py `
    tests/core/test_session_handoff.py tests/integration/test_managed_session.py tests/integration/test_context_cli.py `
    tests/integration/test_usage_terminal.py tests/integration/test_session.py
.\.venv\Scripts\python.exe -m examples.memory
```

## 2026-12-07 CLI 离线联测

用项目 `.venv` 从 `python -m python_agent` 启动独立进程，目标为实际 Petclinic 工作区。Anthropic 协议请求发送到本机模拟端点，Agent Home 和测试记忆放在系统临时目录，配置使用占位凭据。

| 检查 | 结果 |
| --- | --- |
| 审批前参数校验 | 同一批次先发带额外 `workdir` 的 `bash`，再发合法 `search_text`。无效调用在追踪中标记「参数校验失败」，本轮审批事件和 Shell 启动事件均为 0。 |
| 搜索与继续读取 | 在 `src` 内搜索 `findByLastNameStartingWith`，返回 4 个文件中的 14 条命中。逐条核对真实文件行号，包括 `OwnerController.java:145` 和 `OwnerRepository.java:45`。随后调用 `read_file` 读到控制器中的匹配代码。 |
| 单轮记忆复用 | 4 次主模型请求共用 1 次记忆检索。第二次主请求期间停用测试记忆，第三和第四次请求的目录与正文均已移除该条目。上下文压缩后没有再次检索。 |
| 离线追踪与用量 | `--trace-history` 能回查四个工具步骤。用量账本记录 7 次模拟模型请求，包含 4 次主请求、1 次记忆检索、1 次上下文摘要和 1 次轮末记忆提取。 |

本机记录的 `search_text` 用时约 0.13 秒，CLI 进程完整运行约 2.45 秒。Petclinic 的 Git 状态前后一致。这次联测验证工具和提示的实际执行链路，真实 MiMo 的工具选择与整轮耗时待实测。

## 2026-12-07 MiMo 真实 API 联测

在实际 Petclinic 工作区创建已保存会话 `Petclinic MiMo no-prompt 联测 2026-12-07`，会话 ID 为 `f9944b6b1ba741ca82273b5af993093a`。使用 `mimo-flash`（`mimo-v2.6-flash`）及 Anthropic 协议，通过交互命令 `/permissions no-prompt` 切换模式。仅提交一个普通用户轮次，关闭网页工具，启用工作区记忆。北京时间 10:31:44 至 10:32:51，耗时 67.211 秒，轮次 `0a081b0fffc04ccdbf93377ebee8fa45` 已保存为第 1 轮。

### 当轮提示词

> 请在当前 Petclinic 工作区用一轮对话完成只读核对。先自行选择合适工具，在 src 的 Java 源码中定位 findByLastNameStartingWith 的定义与主要调用，记录相对文件路径和行号。再实际调用 read_file 阅读 OwnerController.java 中调用附近的代码。最后必须用 bash 工具原样执行这一条前台 PowerShell 命令交叉核对接口行号：Select-String -LiteralPath 'src/main/java/org/springframework/samples/petclinic/owner/OwnerRepository.java' -SimpleMatch 'findByLastNameStartingWith'。这次 bash 调用只传 command 参数，不要执行其他 Shell 命令。全程只读，只访问本次核对相关的工作区源码。最后分别报告搜索定位、源码阅读、PowerShell 核对的证据，并说明当前搜索按哪个字段匹配。

### 结果

| 检查 | 实际结果 |
| --- | --- |
| 工具选择与搜索 | MiMo 自行选择 `search_text`，范围为 `src` 下的 `*.java`。找到 4 个文件中的 14 条命中，均逐条核对源码行号。生产调用在 `OwnerController.java:145`，仓库接口声明在 `OwnerRepository.java:45`。 |
| 源码读取 | `read_file` 读取 `OwnerController.java`，参数为 `offset=120`、`limit=45`，覆盖第 145 行的调用。 |
| Shell 免审批 | `bash` 只传入 `command`，原样执行指定的 `Select-String`，输出第 45 行。追踪记录 1 条 `no-prompt` 放行，人工审批等待为 0 次，退出码为 0。无效参数拦截沿用第一阶段和离线联测的覆盖。 |
| 单轮记忆复用 | 1 次 `memory_retrieval`、5 次 `main`、1 次轮末 `memory_consolidation`，共 7 次请求，全部成功。轮末记忆处理单独计量。 |
| 用量与工作区状态 | 输入 26,330 token，输出 1,905 token，账本预估 ¥0.03014000，服务商实际扣费待对账。Petclinic 的 Git 状态与已跟踪文件差异的哈希前后一致。 |

### 分析

- 模型请求累计 66.505 秒，占整轮约 99%。其中主模型 55.593 秒，记忆检索 5.299 秒，轮末记忆处理 5.613 秒。`search_text`、`read_file`、`bash` 和 `todo_write` 合计 0.596 秒。本次为只读核对，前次 23 分 24 秒包含搜索功能开发和人工审批，两个任务的整轮耗时无法直接对比。
- 第三条工具完成后，框架插入待办提醒。第 5 次模型请求耗时 5.195 秒，输出仅为 `todo_write`，随后第 6 次模型请求生成最终回复。短任务也会触发这条提醒，可以用同一只读任务做有无提醒的对照，再判断是否值得优化。[待办提醒逻辑](../../src/python_agent/core/loop.py#L72)
- 定位结果准确，业务结论漏答。提示末尾的「当前搜索」有歧义，回复解释了源码工具如何匹配文本。此次实际读取从第 121 行开始，也未覆盖第 98 行读取表单 `lastName` 的位置。Petclinic 的 `/owners` 入口取宠物主人的 `lastName`，随后调用 `findByLastNameStartingWith` 按姓氏前缀查询。回复结尾声称只访问 3 个源码文件，与 4 个命中文件的结果不一致，追踪未记录总扫描文件数。[控制器源码](../../../../learn/01-Spring-Petclinic/spring-petclinic/src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java#L94)

在 Petclinic 目录可回查原回复和工具追踪。

```powershell
pyagent --sessions history f9944b6b1ba741ca82273b5af993093a
pyagent --sessions trace f9944b6b1ba741ca82273b5af993093a 1
```

## 后续优化方向

首版 Python 扫描接入后，用 Petclinic 和较大的工作区记录搜索耗时、候选文件数和截断情况。如果扫描耗时明显，用相同的候选列表、查询和结果上限比较可选的 `rg`（ripgrep）后端。由宿主继续校验候选路径和输出边界，固定 `rg` 的执行参数，并验证两种后端的匹配行号、忽略规则和截断提示一致。缺少 `rg` 的环境仍可使用 Python 后端。

## Petclinic 免审批复测

2026-12-06 16:55 至 17:10，轮次 `1571786584d84ee288c6f39dcb05e108`。用户要求按全名匹配顺序字符，给出 `F`、`gfn` 和 `FG` 正反例，并要求先筛选再分页。模型的待办正确记录了顺序子序列匹配。执行中断时，共执行 41 个工具步骤，停留在读取和定位阶段，未修改文件或执行测试。

| 环节 | 次数 | 耗时 |
| --- | ---: | ---: |
| 整轮 | 1 | 14 分 57 秒 |
| 主模型请求 | 21 | 775.5 秒 |
| 记忆检索请求 | 21 | 72.6 秒 |
| 上下文摘要请求 | 2 | 41.1 秒 |
| 工具执行 | 41 | 6.5 秒 |
| 交互审批等待 | 0 | 0 秒 |

9 次 Shell 调用均记录为 `no-prompt`。整轮比[上次复盘](2026-12-06-owner-search-agent-diagnosis.md#耗时归因)短约 8 分 27 秒，约 99% 的时间仍花在模型请求边界。首次主模型请求用时 108.5 秒，最后一次在等待 173.1 秒后中断。这两轮的任务文本和模型输出有差异，时长用于复盘观察。

步骤 10、32、40 三次读取 `OwnerController.java`，`OwnerControllerTests.java` 和 `findOwners.html` 也各读取三次。已保存归档 `3363e2631e2b42428845f9a0fbe0d2e2` 显示，一次压缩的参考摘要为 `(empty summary)`，用户原始需求仍然保留。先前定位到的入口未进入该摘要。唯一失败的工具步骤是 `rg` 在当时的终端环境不可用，接着用 PowerShell 查询成功。复测依据为本地追踪、用量账本和上下文归档，模型请求内部的时间拆分未知。

## 后续方案（待确认）

### 压缩前保留执行进度

主循环在每批工具结果与调用 ID 配对后，更新一份属于本执行轮次的简短进度记录。首版记录已定位的文件及行区间、实际成功的修改、已执行的定向验证及退出状态、最近的阻塞。每条附工具调用 ID 或可用的归档引用。原始任务和验收要求继续使用 `active_request`，以免它们随摘要改变。待办或模型提出的下一步可作为参考，完成状态要有工具结果支撑。

进度记录独立于消息列表。自动摘要、超长错误后的压缩、同一轮内调用 `compact` 时，`ContextManager` 把存活的进度记录编进压缩后的参考上下文。给记录单独设条数和长度上限，优先保留最近修改、已验结果和当前阻塞，再保留若干关键文件位置。全文仍通过已有归档按需取回。模型摘要为空、结构无效或请求失败时，用这份记录和可用的成对消息尾部继续。旧文件版本的行区间标记为需复查。进度记录及归档是背景证据，工具授权仍由权限流程判定。首版以同轮压缩前后的连续性为验收范围。[主循环](../../src/python_agent/core/loop.py#L26) · [压缩与归档](../../src/python_agent/mechanisms/context/compaction.py#L17)

### 识别重复读取且没有推进

复用同一份进度记录，在完整工具批次结束时判断。首版只观察 `read_file`。按实际工作目录解析并规范化路径，再比较文件版本和实际返回的行区间。同一版本中，已读范围覆盖本次区间时计为重复，单批次内同一份结果只计一次。换文件、阅读新增行区间、文件变化后的重读都算新证据。成功修改任务相关文件、完成一项有可识别结果的定向验证，也会重置连续无进展计数。待办更新、压缩和泛化的工具成功状态不作为推进证据。暂不推断任意 Shell 命令是否为重复读取。

首版可试用以下阈值，并用离线回放校准。自上次推进以来，最近 4 次带工具调用的主模型迭代里，至少有 3 次重复读取，且分布在至少 2 个工具批次时，向模型给一次简短提示，附已读位置和已有结果，让它选一个具体后续动作或说出实际阻塞。提示后的两个工具批次如果仍以重复读取告终且没有新增证据，结束该轮并报告已定位位置、停在何处以及待做事项，状态标为未完成。如果有待确认的正常审批、在途验证或后台结果，等结果后再判断。计数跨同轮压缩保留，记录阈值触发原因和涉及的步骤号，便于追踪复核。[主循环的迭代与停止入口](../../src/python_agent/core/loop.py#L38)

### 定向验收

| 离线场景 | 预期结果 |
| --- | --- |
| 模拟模型定位控制器、仓库接口和测试，随后触发压缩，摘要为空或异常 | 压缩后的模型仍能看到任务要求、已读位置、实际修改与验证状态。工具调用和结果保持配对，历史参考内容不改变授权。 |
| 模拟模型取得相同源码范围后循环重读，期间插入待办更新和一次压缩 | 达到阈值时提示一次。持续无进展则带证据结束本轮，并明确列出未完成工作。校验模型请求与重复工具调用提前结束。 |
| 用不同分隔符读取同一文件，再读取另一段，或在修改文件后读回验收 | 同一版本的别名路径归为一次覆盖，新行区间和修改后的读回视为新证据。 |
| 模拟审批等待、在途后台验证，以及已知失败修复后的复测 | 等正常结果后再判断，修改后的复测继续执行。使用 `MAX_TURNS`、用户中断和 Goal 的现有语义做定向回归。 |

建议先实现并验收压缩后的进度记录，再接入重复读取判断。两个改动可分别通过模拟模型验证，验收指标分别是压缩后保留了哪些证据，以及提示和停止前发生了多少次重复调用。这次只归档复测并写出待确认方案。
