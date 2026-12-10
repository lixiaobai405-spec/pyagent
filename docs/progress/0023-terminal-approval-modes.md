# 0023 · 终端审批模式切换

**完成范围**　提供 `/permissions` 数字折叠菜单和三个直接切换命令。默认逐条审批，会话可记住完整命令和目录，也可对通过宿主检查的同步前台 Shell 调用免逐条审批。

**验证结果**　11 项定向测试通过。核对了菜单选定和取消、会话续接重置、规则匹配和目录绑定、后台和异步审批、硬拒绝、MCP 和会话交接。

**待验收**　Windows Terminal 的实际键盘操作。方向键及鼠标菜单留到 `--tui` 接入。[审批机制](../mechanisms/permissions.md) · [Petclinic 验收](../petclinic-dev/2026-12-06-terminal-approval-modes.md#定向验收)

## 2026-12-07 支持后台派发免审批

前台用户轮次中的 `no-prompt` 同时适用于同步执行和后台派发。通过 56 项定向测试及离线权限示例。原 Petclinic 工作区由真实 Sol 修改兽医分页并派发后台 Maven，追踪记录 `approval=no-prompt`。模型先收到任务号，后收到同任务完成通知，10,157 字符正文逐字符一致。4 项定向 Java 测试通过，测试命令显式跳过 Java 格式校验。[实测和提示词](../petclinic-dev/2026-12-07-vet-pagination-background-sol.md)

## 同一主会话的事件轮沿用审批模式

用户轮收到完成通知后继续使用会话审批模式，独立完成通知轮和定时任务轮也沿用主会话设置。用户轮运行时到期的定时任务先排队。审批通道不可用时，同批后续 Shell 返回同一阻塞原因，然后以无工具请求收尾。通过 124 项定向测试和权限离线示例。Sol 在 Petclinic 原目录完成两种后台接续，三个成功的定向 Maven 任务共 14 项通过，6 次 Shell 均按 `no-prompt` 放行。[真实复测与追踪](../petclinic-dev/2026-12-07-session-event-shell-approval-sol.md)
