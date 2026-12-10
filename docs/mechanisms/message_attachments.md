# 终端消息附件

在普通终端或 `pyagent --tui` 中先添加附件，再输入问题并按 Enter 发送。添加、查看和移除草稿附件都在本机完成。

```text
/attach "logs/build output.log" --lines 120-180
/attach "docs/manual.pdf" --pages 3-5
/attach "D:\Downloads\example.jpg"
/attach --clipboard
/attach --list
请结合日志、手册和图片分析问题。
```

相对路径从启动时选定的工作区根解析。外部文件用明确的绝对路径，带空格的路径请加引号。能在输入行插入文件路径的终端可在 `/attach ` 后拖入文件。附件会先生成一份草稿副本，发送内容以这份副本为准。

## 添加截图与管理草稿

- 在本机 Windows 截图并复制到剪贴板。Textual 中按 `Ctrl+Alt+V` 或点击「粘贴截图」。普通终端输入 `/attach --clipboard`。多张截图要逐次复制和添加。
- `pyagent --tui --tui-clipboard-ctrl-v` 允许 Textual 处理终端透传的 `Ctrl+V`。应用收到该键时，会将图片加入草稿或粘贴剪贴板文字。Windows Terminal 需要解绑或改绑自己的 `Ctrl+V` 粘贴动作才能透传。 [Windows Terminal 键位配置](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/actions#unbind-keys-disable-keybindings)
- `/attach --list` 查看当前目标模型、附件序号和范围，`/attach --remove 2` 移除第 2 项，`/attach --clear` 清空附件。失败、中断和模型切换保留待发送附件。提交成功后清空本轮草稿，退出时丢弃未发送的附件。

| 类型 | 支持格式和额度 |
| --- | --- |
| 文本 | UTF-8 源码、日志、Markdown 等。可用 `--lines 120-180` 取行。 |
| 图片 | PNG、JPG/JPEG、Windows 剪贴板截图共用每条 3 张额度。单张 8 MiB，合计 16 MiB。剪贴板截图保存为 PNG。 |
| PDF | 本地提取文本并保留页码。可用 `--pages 3-5` 选取最多 20 页。扫描页可改用截图。 |
| 文本与 PDF 合计 | 每条消息最多 3 份，提取后的 UTF-8 正文合计最多 128 KiB。选区从 1 开始，包含首尾。 |

图片请求按实际协议、端点和模型 ID 校验。首版识别 GPT-6.2 Sol、GPT-6.1 Terra、MiMo Flash 和 DeepSeek Flash 的既定图片路由。遇到图片能力错误时，可以移除图片或切换到支持的模型后重新发送。

## 保存、续接和重附

- 聊天保存后，图片和选定文本的快照跟随原会话。原文件移动或修改后，可以用 `--sessions continue` 按原模型续接。原消息仍在有效上下文时，追问和工具后续请求会重发该附件。临时会话在退出时清理快照。
- `pyagent --sessions history <会话ID>` 查看轮次及附件序号。`/attach --reuse 4:2` 将当前会话第 4 轮第 2 个快照重新加入草稿。手动 `/compact` 压缩上下文后也能重附。
- 有效上下文中的快照缺失或损坏时，下一次提交会列出对应轮次和名称。可以先恢复原快照，或回答 `y` 在本轮跳过，包含后续工具请求。回车取消提交。对话历史仍可查看。
- `/model` 和 `/context rebuild` 在预览中标出原轮次的附件，带入的是所选问答正文。新会话需要原始文件时，可再次用 `/attach` 添加。未提交的草稿继续跟随当前终端。
- 摘要、目标评估和记忆抽取接收附件名称和类型。用于追踪请求的诊断保留附件名称等元数据。已发送的文件内容保存在会话快照中。

## 离线验收

在项目仓库运行离线示例可检查三张图、日志选行、PDF 选页、原模型续接和切换后的问答带入。

```powershell
.\.venv\Scripts\python.exe -m examples.message_attachments
```

要验收本机实际按键，在 Windows Terminal 中复制一张测试截图，从仓库根运行以下命令。看到测试输入框后，按一次物理键盘的 `Ctrl+Alt+V`。测试会自动发送给模拟客户端，并检查发送内容中有一张有效 PNG。

```powershell
$env:PYAGENT_TEST_TUI_MANUAL_CLIPBOARD = '1'
try {
    .\.venv\Scripts\python.exe -m pytest -s -q tests/integration/test_terminal_tui.py -k manual_screenshot
} finally {
    Remove-Item Env:PYAGENT_TEST_TUI_MANUAL_CLIPBOARD
}
```

[设计文档](../superpowers/specs/2026-12-07-message-attachments-design.md) · [实施计划](../superpowers/plans/2026-12-07-message-attachments.md)
