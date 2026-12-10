# pyagent 终端回复排版

- 类别：功能改进
- 状态：已确认，已通过离线定向验收
- 更新日期：2026-12-06

## 改动前

Petclinic 实战截图中的项目简介以原始 Markdown 展示，包括标题标记、加粗、行内代码和表格分隔符。用户希望改善最终回复的可读性。

CLI 直接打印前台轮次的 `display_text` 或 `text`。可见文本有时包含工具执行说明，轮次结果另有 `final_text` 标记模型最终回复。后台通知使用独立输出路径，聊天历史保存原始最终回复。[终端输出](../../src/python_agent/cli.py#L63) · [轮次结果](../../src/python_agent/core/models.py#L51) · [会话保存](../../src/python_agent/core/session.py#L121)

## 已确认的显示方向

用户选择带外框的回复样式，Markdown 表格要渲染为对齐的终端表格。

## 已实现

- 锁定并同步 Rich 15.0.0。使用 Rich 的 Markdown 和代码高亮，在外面绘制一个面板。采用正文中的原有标题，面板宽度跟随终端并限制在 100 列以内。表格列对齐，超长单元格使用折行。[显示实现](../../src/python_agent/infrastructure/reply_display.py) · [用法与示例](../mechanisms/terminal_reply.md)
- 从前台交互终端接入，只渲染 `final_text` 对应的正文后缀。工具说明前缀、命令与通知的打印顺序沿用原流程。会话保存原始 Markdown。[交互入口](../../src/python_agent/cli.py#L63)

## Claude Code 的渲染方式

Claude Code 团队的 Boris Cherny 公开说明，终端界面从 React 的 Ink 渲染器起步，随后团队对框架做了大量定制。并无已核实的公开依据可确定当前版本使用的具体 Markdown 解析库。官方文档描述了经典和全屏两种渲染模式，全屏模式由应用管理会话滚动。[Boris Cherny 的说明](https://news.ycombinator.com/item?id=45901918) · [Claude Code 终端问题排查](https://code.claude.com/docs/en/troubleshooting#mouse-wheel-scrolls-one-line-at-a-time-in-fullscreen-rendering)

Claude Code 的用户报告展示了全屏模式随窗口宽度重新排布表格的行为。较窄时可能转为逐行的字段名和字段值。这一案例可供 pyagent 窄窗口验收参考。当前需求是为已完成的模型回复增加外框、表格和代码样式，Rich 可在现有 Python CLI 的输出处完成这些功能。[Claude Code 表格排版报告](https://github.com/anthropics/claude-code/issues/82950) · [Rich 表格宽度处理](https://rich.readthedocs.io/en/stable/tables.html)

## 验收结果

- 9 项定向测试通过。模拟 46 列终端核对外框、中文表格列宽、长路径完整折行和代码高亮。覆盖重定向、单次任务、命令、工具说明、追踪、用量和历史原文的相关行为。
- 离线示例通过。使用中英混排的 Petclinic 回复查看表格、路径与 PowerShell 代码块。锁文件检查通过，新增 Rich 和两个传递依赖，既有包锁定记录一致。
- 离线验收使用模拟模型和临时工作区。[定向测试](../../tests/integration/test_session_cli.py) · [本地开发与验证](../environment/README.md#本地开发与验证)
- 用户在 Windows Terminal 的实际 MiMo 对话中确认了新样式。截图可见最终回复外框、列表排版和行内代码高亮，表格折行与代码块高亮有上面的离线验收覆盖。[同期整轮耗时改动](2026-12-06-terminal-trace-duration.md)
