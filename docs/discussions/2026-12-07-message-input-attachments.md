# 终端消息的文件和截图输入

- **类别**　功能现状
- **状态**　已核实
- **更新日期**　2026-12-08

普通终端和 Textual 界面的消息入口都提交字符串。会话将文本写入用户消息，当前界面没有文件上传、拖放附件或粘贴截图的入口。将本地图片路径写入消息只会传递路径文字。当前 Responses 适配器的输入转换也没有图片或文件项的映射。[普通终端](../../src/python_agent/infrastructure/console.py#L67) · [Textual 提交](../../src/python_agent/infrastructure/tui.py#L392) · [会话写入](../../src/python_agent/core/session.py#L118) · [Responses 输入转换](../../src/python_agent/llm/responses_translate.py#L20)

工作区内的 UTF-8 源码、日志或 Markdown 可以通过相对路径引用，由 Agent 的 `read_file` 工具读取。该工具按 UTF-8 打开文件，无法把 PNG、JPG 或 PDF 作为附件送给模型。可以先将截图中的文字识别出来，或将 PDF 所需内容导出成文本，再粘贴到消息中或保存到工作区供读取。[文件工具](../../src/python_agent/tools/files.py#L61) · [工作区路径边界](../../src/python_agent/infrastructure/workspace.py#L22)

## 附件设计讨论

- **正式设计**　[终端消息附件设计](../superpowers/specs/2026-12-07-message-attachments-design.md)
- **实施计划**　[终端消息附件实施计划](../superpowers/plans/2026-12-07-message-attachments.md)

### 第一轮已确认

1. **交互入口。** 普通终端与 Textual 共用 `/attach "<路径>"`，本机 Windows 可用 `/attach --clipboard` 读取截图。Textual 增加「粘贴截图」动作，默认 `Ctrl+Alt+V`，`Ctrl+V` 可选。添加后显示待发送附件，在用户提交消息时随正文发给当前模型。[共用终端循环](../../src/python_agent/cli.py#L186) · [Textual 粘贴事件](https://textual.textualize.io/api/events/#textual.events.Paste) · [Windows 剪贴板格式](https://learn.microsoft.com/en-us/windows/win32/dataxchg/clipboard-formats)
2. **首版文件范围。** 本地读取 UTF-8 文本附件，PNG、JPG 和剪贴板截图送入模型的图像输入。PDF 首版在本地提取可选页文本并保留页码，扫描件和关键图表可以先附截图。Native PDF（原生 PDF 输入）、OCR（光学字符识别）和 Word、Excel 等格式留待之后讨论。OpenAI Responses 可原生处理 PDF，图像模型会同时接收提取文字和页图。[OpenAI 文件输入](https://developers.openai.com/api/docs/guides/file-inputs)
3. **模型覆盖。** 首版用同一附件入口验证 GPT-6.2 Sol、GPT-6.1 Terra、MiMo Flash 和 DeepSeek Flash。四个模型都接收本地处理后的文本和 PDF 文本。图片沿用各模型现有协议，OpenAI Responses 用 `input_image`，MiMo 的 Anthropic Messages 用 `image`，DeepSeek Flash 的 Chat Completions 用 `image_url`。正文与图片在同一个用户消息中发送。[DeepSeek 项目配置](../../model/deepseek/models.toml) · [GPT-6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) · [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) · [MiMo 图像理解](https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/multimodal-understanding/image-understanding) · [DeepSeek 图像理解](https://api-docs.deepseek.com/guides/vision/)

用户交互、附件读取和能力检查共用一套实现。协议适配器生成服务端要求的内容块。能力按模型与现用连接判断。同一厂商的 DeepSeek Flash 和 Pro 可走同一种协议，公开文档仅列出 Flash 支持图像。选择无法处理图片的模型时，建议保留当前草稿并提示可选操作，等待用户决定。[DeepSeek 模型能力表](https://api-docs.deepseek.com/quick_start/pricing/)

### 拟议操作示例

在 pyagent 聊天提示符下逐行输入。每条 `/attach` 把一项加入当前草稿。提交下一条普通消息时，正文和草稿中的附件一起发给当前模型。

```text
python-agent >> /attach "logs/server error.log"
python-agent >> /attach --clipboard
python-agent >> 请结合日志和截图定位报错原因。
```

第一条命令的参数是工作区内已保存文件的相对路径。已保存的 PNG、JPG、PDF 同样用文件路径添加。第二条命令读取已经复制到 Windows 系统剪贴板中的截图，用户先完成截图与复制。支持拖入路径的终端可在 `/attach ` 之后插入文件路径，确认路径后按 Enter。

### 已确认的路径范围

首版允许通过 `/attach "D:\Downloads\error.png"` 添加工作区外的文件。这个入口授权读取用户明确指定的单个文件，Agent 的文件工具仍按各自的工作区权限执行。添加后纳入同一待发送列表。

### 截图直接粘贴方案

在本机 Windows 的 Textual 聊天输入区增加「粘贴截图」动作。用户截完图回到终端，按专用键或点按钮，当场读取系统剪贴板里的图片并加入草稿。首版默认键为 `Ctrl+Alt+V`，实际组合需要在 Windows Terminal 验收。普通终端可使用 `/attach --clipboard` 触发同一读取动作。

Windows Terminal 默认接管 `Ctrl+V` 和 `Ctrl+Shift+V`，Textual 的常规粘贴事件传入文本。启用可选的 `Ctrl+V` 时，由用户选配终端键位，让按键传给 pyagent，再由 pyagent 根据剪贴板内容处理图片或文本。[Windows Terminal 粘贴和解绑](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/actions#unbind-keys-disable-keybindings) · [Textual 粘贴事件](https://textual.textualize.io/api/events/#textual.events.Paste)

### 第二轮已确认

4. **提交条件。** 发送附件时填写正文，例如「识别这张截图里的报错」。仅添加截图后按空回车时保留草稿，提示填写问题。`/help` 等本地命令可以随时使用，下一次普通消息仍可带上草稿中的附件。
5. **原会话续接。** 在本机保存实际发给模型的附件内容副本，使原文件修改或删除后仍可在同一会话继续追问。聊天历史和追踪记录显示附件名称、类型或引用。附件保留时长和续轮传输规则另行确认。[现有续接存储](../mechanisms/conversation_sessions.md#重建模型切换与续接)
6. **跨会话带入。** 首版 `/model` 和 `/context rebuild` 带入选中的问答正文，预览标出原轮次含附件。在新会话需要原图或文件时，由用户重新添加。[现有问答带入](../../src/python_agent/model_cli.py#L43)
7. **大小和读取范围。** 首版设附件数量和发送量上限。遇到长日志或长 PDF，提示选取行范围或页范围。组合中任一附件不合格时保留草稿，待用户调整后再发送完整的选择。用户补充确认首版可在同一条消息中连续添加最多 3 张截图。

### 第三轮已确认

8. **图片怎么计数。** 剪贴板截图与本地 PNG、JPG 共用每条消息最多 3 张图片的额度，例如 2 张截图加 1 张 JPG。文本文件与 PDF 按自己的额度计算。
9. **附件快照保留多久。** 已保存会话的附件跟随原会话的本机数据保留。临时会话退出时清理其附件，未发送草稿也随本次交互结束。原会话的附件引用以发送时的内容为准。
10. **什么时候再次发送附件。** 原会话追问、工具后续请求和续接时，只要原消息仍在有效上下文，附件就随主模型请求重新发送。摘要、记忆和目标评估只使用附件名称和类型。手动 `/compact` 移出旧消息后，其附件快照可在用户需要时显式重附。[当前上下文行为](../mechanisms/context.md#默认完整输入与手动压缩)
11. **范围命令与初始限额。** 使用 `/attach "logs/server.log" --lines 120-180` 和 `/attach "docs/manual.pdf" --pages 3-5`，范围从 1 起算并包含两端。单张图片最多 8 MiB，每条消息图片合计最多 16 MiB。文本与 PDF 可合计添加 3 个文件，提取文本合计最多 128 KiB，单个 PDF 一次最多选 20 页。

### 第四轮已确认

12. **查看与移除草稿附件。** `/attach --list` 显示序号、名称、大小及已选范围，`/attach --remove 2` 移除第 2 项，`/attach --clear` 清空待发送附件。Textual 显示同一列表，保留已输入的正文。
13. **切换模型和提交失败后的草稿。** 未发送的草稿跟随当前终端。切换或重建后显示草稿和新的目标模型，用户按 Enter 再按新模型能力检查并发送。校验失败、中断或本轮失败时保留草稿，成功完成本轮后清空。跨会话带入已发送问答的规则沿用 Q6。
14. **重新添加原会话的历史附件。** 历史中的附件按轮次内编号显示。`/attach --reuse 4:2` 将当前会话第 4 轮的第 2 个附件加入草稿，使用发送时快照，并再次检查当前模型和限额。
15. **历史附件缺失。** 会话和离线历史可以打开，并标出缺失的附件。原消息仍在有效上下文且下次请求需要该附件时，发送前提示用户恢复或明确跳过缺失项。本轮有效附件和草稿保留。

Q1–Q15 汇总于正式设计。以模拟客户端和本机终端完成离线验收后，真实 API 测试等待用户授权。

## 暂停后复查（2026-12-08）

- Pillow 与 pypdf 已加入依赖锁。文本与图片读取、剪贴板入口、快照存储、会话接线和请求物化均有部分代码。附件命令、TUI 草稿联动及跨会话验收用例尚未落地。最新交付索引登记至 0034，其完整会话回归也受到当前附件导入阻塞影响。[最近交付](../progress/0034-builtin-skills.md)
- `tests/mechanisms/test_attachments.py` 和 `tests/integration/test_model_switching.py` 都在收集阶段报 `ModuleNotFoundError: python_agent.mechanisms.pdf_text`。CLI 帮助入口仍可输出。`AgentSession` 已传入 `attachment_store`，`create_components` 尚未接收该参数，补齐导入后需一并复验。[附件导入](../../src/python_agent/mechanisms/attachments.py#L14) · [会话构造](../../src/python_agent/session.py#L43) · [组件组装](../../src/python_agent/bootstrap.py#L87)
- 建议给原实施计划增加恢复检查点，先修复导入链和组装接口，再用零真实请求复验普通会话和现有模型切换。实施前基线为 37 项通过、2 项失败，两个失败分别涉及上下文重建和 Textual 历史步骤。恢复测试收集后复跑并独立归因。
- 建议先交付一条可离线验证的端到端链路，选择 UTF-8 文本附件，经普通终端草稿发送给模拟 SDK，完成会话保存并按原模型续接。再扩展图片、PDF、另外两种协议与 Textual 操作。请求物化接入时，同时验证 `--trace-payloads` 和辅助请求的附件正文与图片数据隔离。[诊断载荷写入](../../src/python_agent/mechanisms/trace/runtime.py#L121)
- Q1–Q15 的功能范围和真实 API 授权条件继续作为验收依据。本次复查记录了计划调整建议，正式计划及实现留待后续决定。

## 恢复实施与中断归因（2026-12-08）

- 上次暂停时，附件代码已经接入了对 `pdf_text` 的引用，解析模块还未落地，`AgentSession` 和 `create_components` 的参数也还未对齐。这两处使普通会话与附件测试一同受阻，均已补齐。
- 上下文重建夹具仍使用旧的 `ToolExecutor.execute` 参数签名，补充转发 `request` 等现行参数后通过。最初同批出现的 Textual 历史测试失败在复跑中未复现。当前证据说明是分步实施中停在接线阶段，加上旧测试夹具未对齐。没有发现近期其他功能变更使附件设计无法实施的证据。
- 附件实现与离线结果见 [实施计划](../superpowers/plans/2026-12-07-message-attachments.md) 和 [验收记录](../verification.md#终端消息附件2026-12-08)。真实附件 API 请求仍在等待单独授权。
- Windows Terminal 的真实终端输入序列暴露了组合键绑定差异。Textual 把修饰键规范化为 `alt+ctrl+v`，应用现使用该标识，并继续显示 `Ctrl+Alt+V`。新版测试经过解析器和 Windows 控制台输入队列，覆盖了原来直接构造按键名字时漏掉的环节。普通终端的原生剪贴板实贴已补验，手动键位用例见 [离线验收](../mechanisms/message_attachments.md#离线验收)。
