# 终端回复排版

前台交互终端使用 Rich 渲染模型最终回复。标题和列表按 Markdown 排版，表格的长单元格会折行，标明语言的代码块可获得语法高亮。外框根据当前终端宽度绘制，最多占 100 列。

交互入口同时检查标准输入和标准输出是否连接到终端。单次任务及重定向输出保留原始文本；命令、用量、追踪和后台通知继续各自输出。轮次中还有工具说明时，终端先按原样打印该说明，再画出最终回复的外框。聊天历史保存模型原始文本。[交互入口](../../src/python_agent/cli.py#L63) · [Rich 显示实现](../../src/python_agent/infrastructure/reply_display.py)

运行示例可在 PowerShell 中查看 Petclinic 回复的离线排版。

```powershell
.\.venv\Scripts\python.exe -m examples.terminal_reply
```

示例直接调用显示层，无需模型配置。[Petclinic 实战验收](../petclinic-dev/2026-12-06-terminal-reply-formatting.md#验收结果)
