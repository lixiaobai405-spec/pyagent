# pyagent 审批模式切换

- 类别：功能改进
- 状态：已实现，通过定向验收
- 更新日期：2026-12-06

## 改动前核实的行为

- 宿主的 `PermissionPolicy` 在 `PreToolUse` 阶段执行。普通聊天里的「我同意所有审批」属于模型输入，Shell 仍由终端逐条确认。现有 CLI 和交互命令没有切换审批模式的入口。[审批策略](../../src/python_agent/mechanisms/permissions.py) · [工具执行](../../src/python_agent/tools/executor.py) · [交互命令](../../src/python_agent/cli.py)
- 内建文件工具对工作区内的正常读写直接执行，并拒绝解析后越界的路径与用户数据目录。Shell 子进程以当前系统账户权限执行，工作目录只是启动位置。[工作区路径](../../src/python_agent/infrastructure/workspace.py) · [Shell 执行](../../src/python_agent/tools/shell.py#L192)
- 已启用的网页工具当前没有逐次审批。MCP 调用的审批取决于宿主注册的工具策略。前台发起的后台 Shell 命令可以在派发前审批，异步线程中新发起且需要人工审批的调用会被拒绝。[组件组装](../../src/python_agent/bootstrap.py) · [MCP 策略](../../src/python_agent/mechanisms/mcp/adapter.py#L79)

## 第一轮设计取舍

Codex 将沙箱边界与审批策略分开。桌面端的「帮我批准」会把符合条件的审批请求交给独立的审核 Agent。pyagent 可以先以用户明确授权的规则降低重复审批。[Codex 沙箱与审批](https://learn.chatgpt.com/docs/agent-approvals-security#sandbox-and-approvals) · [Codex 自动审核](https://learn.chatgpt.com/docs/sandboxing/auto-review)

| 拟议档位 | 行为 |
| --- | --- |
| `ask` 人工审批 | 沿用现状。常规工作区文件工具直接执行，Shell 和策略要求确认的 MCP 调用由用户审核。 |
| `rules` 按规则批准 | 工作目录及完整命令匹配用户明确授权的规则时自动放行，其余继续询问。 |
| `no-prompt` 免逐次询问 | 当前会话明确开启后，符合宿主策略的前台操作跳过重复询问。若覆盖 Shell，命令可按当前 Windows 账户权限访问外部资源。 |

建议使用本地 `/permissions` 显示和切换当前档位，默认 `ask`，权限放宽暂限当前运行会话。变更适用于之后的工具调用，已经派发的操作和正在运行的子进程仍按原授权执行。访问边界、联网开关和后台限制的具体范围随设计确认。

第一轮先确认是否将首版限定为审批方式切换，并延用现有文件工具边界及后台策略。扩展外部路径或建立可执行的系统沙箱属于独立范围。

## 已确认的免审批行为

- 新运行会话从 `ask` 开始。用户开启 `no-prompt` 后，当前会话中的前台 Shell 命令无需逐条审批，也无需预先录入命令规则。
- 免审批只在当前运行会话生效。建议以当前 `AgentSession` 实例为生效范围。退出后续接、模型切换实际创建后继会话、上下文重建时，新会话从 `ask` 开始。[会话创建与交接](../../src/python_agent/cli.py#L179)
- 用户要求用可收起的菜单选择三档审批模式。

## 第二轮设计

### 菜单

- 在聊天提示符处输入 `/permissions`，在当前位置展开三档单选菜单并标出当前档位。选中并提交后收起菜单，显示一行切换结果。取消恢复聊天提示符并保留原档位。仅在普通输入提示处打开，避免与进行中的命令审批混用。
- 当前文本 CLI 可复用 Rich 的临时显示和 `ConsoleBroker` 的独占输入，先提供数字选择和空输入取消。Textual 的 `--tui` 界面可用方向键、Enter、Esc 和鼠标操作同一菜单模型。两个入口共用策略和切换结果，输入方式可独立演进。[现有终端输入](../../src/python_agent/infrastructure/console.py) · [Rich 临时显示](https://rich.readthedocs.io/en/stable/live.html#transient-display) · [Textual 输入](https://textual.textualize.io/guide/input/) · [TUI 接入设计](2026-12-06-pyagent-tui-integration-design.md)
- 保留 `/permissions ask|rules|no-prompt` 作为直接切换方式。切换由终端宿主处理，状态存放在运行会话中。菜单结果和后续追踪应区分人工批准与按模式免审批。

### 免审批判定

- 建议先保留参数校验和宿主硬拒绝规则，再根据活动档位决定是否询问。通过检查的前台 Shell 调用在 `no-prompt` 下直接执行。
- 建议以前台用户的活动提交为执行来源，且实际同步执行时才适用。主线程收到带 `run_in_background=true` 的调用时，仍按后台派发前的规则判断。计划任务、后台通知和队友调用沿用各自的权限。TUI 的前台执行线程按其可信来源识别。[执行器的后台派发](../../src/python_agent/tools/executor.py#L31) · [TUI 审批来源设计](2026-12-06-pyagent-tui-integration-design.md#用执行来源判断是否能请求审批)
- 建议首版仅为 Shell 增加审批模式判定。内建文件路径检查、MCP 的宿主策略和联网设置各自执行。

### 已确认并实现

1. 保留硬拒绝，后台命令仍按原规则审批。免审批仅用于当前用户发起的同步前台 Shell 调用。
2. 文本 CLI 使用 Rich 临时菜单，数字加回车确认，空回车取消。选定后清除菜单。直接切换命令仍可用。方向键和鼠标接入随 `--tui` 实现。
3. `rules` 档审批时输入 `a`，批准并记住当前执行目录和完整命令。目录在询问前绑定，同一调用执行时沿用这个目录。规则和模式在重新打开或交接会话时恢复默认。

### 当前硬拒绝清单

Shell 命令文本命中任一拒绝片段时直接拒绝，三个档位共用清单。源码按区分大小写的子串匹配运行，清单为 `rm -rf /`、`sudo`、`shutdown`、`reboot`、`mkfs`、`dd if=`。命令参数必须是字符串，前台免审批路径也会拒绝含隐藏终端控制字符的命令。内建文件工具的工作区边界是独立检查。[当前策略](../../src/python_agent/mechanisms/permissions.py#L13)

### 定向验收

11 项测试和离线示例通过。覆盖数字菜单选择和取消后清除、权限只在终端处理、续接恢复 `ask`、完整指令和工作目录匹配、保留硬拒绝、后台和通知调用以及现有会话交接。菜单验收通过模拟按键核对 Rich 的终端清除和光标恢复输出。Shell 用例使用模拟处理器。Windows Terminal 实际键盘操作可在下一次使用时查看。[终端命令测试](../../tests/integration/test_session_cli.py) · [审批行为测试](../../tests/integration/test_session.py) · [运行机制](../mechanisms/permissions.md)
