"""Interactive terminal entry point for the session approval mode."""

from .infrastructure.agent_home import StorageError
from .mechanisms.permissions import APPROVAL_MODES, FULL_ACCESS


PERMISSIONS_INTERACTIVE_ONLY = "/permissions 是终端交互命令，请先进入终端会话。"
DESCRIPTIONS = {
    "ask": "逐条询问",
    "rules": "按本会话授权规则批准",
    "no-prompt": "同一主会话的用户轮和事件轮均免逐条 Shell 审批",
    FULL_ACCESS: "所有会话完全访问，本机 Shell 和 MCP 免审批",
}
PERMISSIONS_USAGE = f"/permissions [{'|'.join(APPROVAL_MODES)}]"


def handle_permissions_command(query, policy, console):
    parts = query.split()
    if len(parts) == 1:
        choices = {str(number): mode for number, mode in enumerate(APPROVAL_MODES, 1)}
        lines = [f"{number}  {DESCRIPTIONS[mode]}  {mode}"
                 + ("  [当前]" if policy.mode == mode else "")
                 for number, mode in choices.items()]
        try:
            choice = console.choose_number(lines, choices)
        except (EOFError, KeyboardInterrupt):
            return
        if not choice:
            return
        mode = choices.get(choice)
    else:
        mode = parts[1] if len(parts) == 2 else None
    if mode not in APPROVAL_MODES:
        console.print(f"用法：{PERMISSIONS_USAGE}")
        return
    previous = policy.mode
    try:
        policy.set_mode(mode)
    except StorageError as exc:
        console.print(str(exc))
        return
    suffix = " · 已为所有会话关闭完全访问" if previous == FULL_ACCESS and mode != FULL_ACCESS else ""
    scope = "全局" if mode == FULL_ACCESS else "当前会话"
    console.print(f"审批方式 · {mode}（{DESCRIPTIONS[mode]} · {scope}）{suffix}")
