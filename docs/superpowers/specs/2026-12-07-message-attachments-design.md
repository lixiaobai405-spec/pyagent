# 终端消息附件设计

- **日期**　2026-12-07
- **状态**　用户已确认 Q1–Q15
- **依据**　[讨论与逐轮确认](../../discussions/2026-12-07-message-input-attachments.md#附件设计讨论) · [项目术语](../../../GLOSSARY.md)
- **实施计划**　[终端消息附件实施计划](../plans/2026-12-07-message-attachments.md)

## 目标与范围

普通终端和 Textual 使用同一套消息附件。用户可以在一条消息中发送正文、UTF-8 日志或源码、PNG/JPG、Windows 剪贴板截图，以及本地提取的 PDF 页面文本。图片与正文进入同一个用户消息。首版覆盖 GPT-6.2 Sol、GPT-6.1 Terra、MiMo Flash 和 DeepSeek Flash，沿用它们现有的端点、协议、代理与普通会话身份。

PDF 正文由本地解析器提取，按原页码呈现。只有扫描图像的所选页会提示改用截图。扫描图像文字识别、原生 PDF 页图传输以及 Word、Excel 等格式另行设计。已有的 `read_file` 工具继续提供工作区文件读取能力。

## 添加、预览与发送

| 入口 | 行为 |
| --- | --- |
| `/attach "src/main.py"` | 从选定工作区根解析相对路径。 |
| `/attach "D:\Downloads\error.png"` | 读取用户明确指定的本地绝对路径，包括工作区外的文件。 |
| `/attach "logs/server.log" --lines 120-180` | 添加选中的行，保留范围信息。 |
| `/attach "docs/manual.pdf" --pages 3-5` | 添加选中的 PDF 文本页，保留原页码。 |
| `/attach --clipboard` | 在本机 Windows 读取当前剪贴板图片。 |
| `/attach --list` | 显示待发送附件序号、名称、大小与范围。 |
| `/attach --remove 2`、`/attach --clear` | 移除指定项或清空待发送附件，保留已输入正文。 |
| `/attach --reuse 4:2` | 把当前会话第 4 轮的第 2 个附件快照重新加入草稿。 |

Textual 的「粘贴截图」与剪贴板命令共用同一个读取入口。默认快捷键为 `Ctrl+Alt+V`，只在聊天输入时触发。可用 `pyagent --tui --tui-clipboard-ctrl-v` 选择接管 `Ctrl+V`。Windows Terminal 默认优先处理文本粘贴，需要由用户选择让键位透传给应用。透传时，图片加入草稿，文本沿用普通粘贴。剪贴板为空或只含文件列表时提示使用对应的文件路径命令。能将路径插入输入行的终端可通过拖入路径辅助输入 `/attach`。 [Textual 粘贴事件](https://textual.textualize.io/api/events/#textual.events.Paste) · [Windows Terminal 键位](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/actions#unbind-keys-disable-keybindings)

草稿跟随本次终端交互，按添加顺序预览附件和当前目标模型。添加时取得这份内容的草稿副本，原文件随后改变也不会改变预览所代表的内容。附好截图后，用户填写正文并按 Enter 才发送，空回车提示填写正文。本地命令继续可用，模型切换、上下文重建或发送失败保留草稿。切到新模型后，在请求前按目标重新校验。临时会话完成一轮后清空本轮草稿，已保存会话在轮次提交成功后清空。校验失败、中断、取消或保存失败时可继续编辑草稿。

外部绝对路径只授予附件入口读取指定文件的权限。相对路径保持在选定工作区内，系统链接按解析后的目标判断。读取范围限于文件系统上的普通文件，目录、设备和 Agent Home 内部数据路径单独报错。文件路径是参数，使用原生文件接口打开。显示名称使用文件名，待发送预览可以标明「工作区外」。文件内容按参考资料处理。日志、追踪和模型提示无需暴露本地绝对路径。

## 类型、范围与用量边界

| 项目 | 首版规则 |
| --- | --- |
| 图片 | 本地 PNG、JPG/JPEG 与剪贴板截图每条消息共用 3 张额度。单张原始图片最多 8 MiB，合计最多 16 MiB，额度按编码为 Base64 前的图像数据计算。截图规范化为 PNG。示例 `2 张截图 + 1 张 JPG` 占满图片额度。 |
| 文本和 PDF | 每条消息合计 3 个文件，提取后的 UTF-8 文本合计最多 128 KiB。文本解码及内容识别在本地完成。 |
| 范围 | `--lines` 只适用于文本，`--pages` 只适用于 PDF。从 1 开始，首尾均包含。单个 PDF 每次最多选 20 页。未指定范围时选取全文，超过额度提示选范围。 |
| 校验结果 | 无效序号、范围越界、格式不符、读取失败、限制超出和模型不支持各有可处理的提示。某项不合格时保留草稿，待调整后再发送。文本与图像载荷在整个请求组装完成后才交给 SDK。 |

编码前按实际内容验证 PNG/JPEG，限制解码资源。日志按选区增量读取；PDF 只解析用户选择的页，并对解析资源设边界。混合 PDF 的空白或无文本页在预览中标注页码；如果选区完全没有文本，则提示用截图。Base64 是接口传输格式，仅在请求组装时生成。 [PDF 提取边界](https://pypdf.readthedocs.io/en/stable/user/extract-text.html) · [Pillow 图片资源限制](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.MAX_IMAGE_PIXELS)

## 内部消息与协议适配

CLI 会话接受 `submit(query, *, attachments=())`。已有调用继续使用 `submit(query)` 的文本路径。含附件时，内部用户消息以原有正文加附件引用表示。引用只包含本地快照标识、显示名、种类、媒体类型与选取范围。发送给模型前，从当前会话解析引用并构造请求内容。同一份已准备的内容服务三个适配器。

| 当前模型 | 协议 | 图片内容块 |
| --- | --- | --- |
| GPT-6.2 Sol、GPT-6.1 Terra | OpenAI Responses | `input_image`，同一用户消息中的文字为 `input_text` |
| MiMo Flash | Anthropic Messages | `image` 与 `source.type = "base64"` |
| DeepSeek Flash | Chat Completions | `image_url`，使用内联图片数据 URL |

普通文本和 PDF 提取文本由适配器组合为协议的文本内容，显示名称与行页范围用于引用资料。图片能力按实际请求的端点、协议和模型 ID 判断。替代模型在启动请求前同样核验能力。DeepSeek Pro 或未知路由遇到图片时提示移除或手动换模型，保留草稿及原来的文本、工具调用和推理回放行为。 [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) · [MiMo 图像理解](https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/multimodal-understanding/image-understanding) · [DeepSeek 图像理解](https://api-docs.deepseek.com/guides/vision/)

## 快照、续接与交接

- **本机快照。** 保存实际发送的图像或选定文本。对已保存会话，快照跟随原会话，发布轮次之前确保所有引用均可读取。临时会话的快照在退出时清理，未发送草稿仅在本次终端交互保留。原文件修改、移动或删除后仍可通过快照续接。
- **历史与追踪。** 轮次历史按发送顺序显示轮次内的附件编号、名称、类型和范围。历史记录可加可选附件元数据，原有无附件记录照常解析。轮次提交沿用现有会话写锁和发布顺序。持久化和 Trace（追踪）中记录元数据及引用，图像字节与附件正文保存在附件快照中。
- **续轮传输。** 原消息仍在有效上下文时，普通追问、工具后续请求和原模型续接均从快照取回附件。摘要、记忆和目标评估只接收名称和类型。手动 `/compact` 将旧消息移出后，原快照继续可用，用户通过 `--reuse` 显式重附。
- **跨会话。** `/model`、`/context rebuild` 继续带入选中的历史问答正文，预览标注原轮次含附件。新会话需要针对文件继续分析时显式添加。尚未发送的草稿仍在当前终端。
- **缺失快照。** 会话仍可打开，历史显示缺失项。如果下一次主请求涉及缺失引用，发送前列出对应轮次、编号和名称。用户可恢复相同内容，或明确确认本轮跳过指定缺失项。拒绝或取消后可继续查看并编辑草稿。跳过对本轮及其工具后续请求有效，后续轮次仍可恢复原引用。

## 离线准入与实际请求

1. 定向覆盖附件解析、三种协议的请求结构、回合写入与续接、草稿失败恢复及新的输入上限。
2. 用隔离工作区、合成日志、测试图片和 PDF 在普通终端与 Textual 跑同一流程。Windows Terminal 的本机验收验证剪贴板、快捷键和文本粘贴，模型请求使用模拟客户端。
3. 离线通过后记录检查结果。真实 API 是单独的授权阶段。模型、授权范围和请求数按当时的批准执行，保留现有代理及用量记录路径。
