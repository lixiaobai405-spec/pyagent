# 终端消息附件实施计划

> **执行说明**　按任务顺序使用 `subagent-driven-development` 或 `executing-plans`，以复选框记录进度。项目改动和验证沿用工作区约定，Git 提交及真实 API 请求分别取得授权后执行。

**目标**　让普通 CLI 和 Textual 通过同一入口添加文本、PNG/JPG、截图及 PDF 文本，支持会话续接、历史重附和三种协议格式。

**架构**　终端保留可编辑草稿，附件机制负责有界读取和快照，现有会话保存轻量引用。请求组装区分主模型和辅助模型，现有适配器各自生成服务端内容块。

**技术栈**　项目 `.venv`、Python 3.11+、Textual、现有 OpenAI 和 Anthropic SDK、pytest。拟采用 Pillow 做图片检查和 Windows 剪贴板读取，采用 pypdf 提取本地 PDF 文本。按项目依赖变更流程考虑纳入 `pyproject.toml` 和 `uv.lock`。

[正式设计](../specs/2026-12-07-message-attachments-design.md) · [确认记录](../../discussions/2026-12-07-message-input-attachments.md) · [项目约定](../../conventions/README.md) · [开发环境](../../environment/README.md)

## 恢复检查点（2026-12-08）

- [x] 补全 PDF 解析模块，使既有会话入口和附件测试恢复导入。
- [x] 补齐会话与组件组装的附件存储参数，先用普通终端及模拟 SDK 核对文本附件的保存和原模型续接。
- [x] 用现行工具执行参数修复上下文重建夹具。恢复后模型切换、上下文和 TUI 回归通过。
- [x] 在协议接线时一起核对 `--trace-payloads` 和辅助请求。主模型收到附件载荷，诊断、压缩摘要、记忆抽取与目标评估使用附件元数据。

## 文件分工

| 文件 | 本轮职责 |
| --- | --- |
| `src/python_agent/mechanisms/attachments.py` | 定义 `AttachmentRef`、`PreparedAttachment`、`AttachmentError`，有界读取内容，验证范围、类型和同条消息的额度。 |
| `src/python_agent/mechanisms/attachment_store.py` | 用 `AttachmentStore` 保存、读取和校验原会话的快照；临时会话使用隔离的短期存储。 |
| `src/python_agent/infrastructure/clipboard.py`、`src/python_agent/mechanisms/pdf_text.py` | 提供本机剪贴板与 PDF 提取入口，并可替换为测试桩。 |
| `src/python_agent/attachment_cli.py`、`src/python_agent/cli.py`、`src/python_agent/commands.py` | 解析附件命令，管理 `AttachmentDraft` 并在共用交互循环中预览、提交、处理缺失项。 |
| `src/python_agent/infrastructure/tui.py`、`src/python_agent/infrastructure/tui_console.py` | 草稿展示、剪贴板动作和无头测试入口。 |
| `src/python_agent/session.py`、`src/python_agent/core/session.py`、`src/python_agent/bootstrap.py`、`src/python_agent/mechanisms/conversations.py` | 接线、提交用户轮次、原子发布附件引用和恢复附件上下文。 |
| `src/python_agent/llm/attachment_input.py`、`src/python_agent/llm/translate.py`、`src/python_agent/llm/responses_translate.py`、`src/python_agent/llm/anthropic.py`、`src/python_agent/llm/openai.py`、`src/python_agent/llm/responses.py` | 按实际模型路由校验图片与物化三种协议的数据。 |
| `src/python_agent/model_cli.py`、`src/python_agent/session_cli.py`、`src/python_agent/mechanisms/context/rebuild.py`、`src/python_agent/mechanisms/context/compaction.py` | 历史编号、文本带入预览、重建和手动压缩。 |

## 任务 1 · 加入和校验附件，建立确定的离线输入

**文件**　新建 `src/python_agent/mechanisms/attachments.py`、`src/python_agent/mechanisms/pdf_text.py`、`src/python_agent/infrastructure/clipboard.py` 和 `tests/mechanisms/test_attachments.py`。按依赖流程更新 `pyproject.toml`、`uv.lock` 和 `docs/environment/README.md`。

- [x] 在仓库根执行 `git status --short --branch`，核对现有改动。用 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_model_switching.py tests/integration/test_context_cli.py tests/integration/test_terminal_tui.py` 记录本轮改动前的直接回归基线。
- [x] 写解析测试。用 `tmp_path` 生成 UTF-8 文本（含中文、BOM 和 CRLF）、带页标记的短 PDF、可验证的 PNG/JPEG 和伪装成图片的字节。添加用例覆盖相对路径、外部绝对路径、相对路径越界、目录、Agent Home 路径、损坏图片、无文本或加密 PDF、范围越界和第 4 张图片。
- [x] 记录分步实施的阻塞现场。首次复查时附件测试在收集阶段因 `pdf_text` 尚未落地失败。模块补齐后开始运行行为测试。
- [x] 实现 `load_file_attachment(workspace, path, *, lines=None, pages=None) -> PreparedAttachment`。从工作区根解析相对路径，解析真实目标后检查边界；绝对路径按用户输入读指定文件。对文本递增读取并验证 UTF-8，超上限返回 `AttachmentError`；对 PNG/JPEG 先验文件内容、大小和解码资源，再保存有效字节；对 PDF 只提取选区，逐页验证已提取量并标记原页码。异常输出只用文件显示名与处理建议。依照现有项目授权和依赖管理方式锁定所选依赖，再在隔离环境启用。
- [x] 实现 `load_clipboard_attachment(reader) -> PreparedAttachment`。默认 Windows 读取器在用户触发时读取系统剪贴板并生成 PNG。文件列表、无图片与非本机环境返回可操作提示。无头测试注入内存 PNG 或受控错误，真实剪贴板放在离线验收阶段检查。
- [x] 提供 `validate_attachment_limits(items)`。验证三图、单图 8 MiB、图片合计 16 MiB、文本/PDF 合计 3 项、UTF-8 合计 128 KiB、单个 PDF 最多 20 页。以刚好达到上限为通过、再多一项或一字节为失败。

```python
def test_images_share_one_limit(prepared_png, prepared_jpg, prepared_screenshot):
    first_three = [prepared_screenshot, prepared_png, prepared_jpg]
    validate_attachment_limits(first_three)
    with pytest.raises(AttachmentError, match="最多 3 张"):
        validate_attachment_limits([*first_three, prepared_screenshot])
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_attachments.py`。预期正反用例均通过，且范围与体积边界可由合成文件重复验证。

## 任务 2 · 保存轻量引用和原会话快照

**文件**　新建 `src/python_agent/mechanisms/attachment_store.py` 和 `tests/mechanisms/test_attachment_store.py`。修改 `src/python_agent/mechanisms/conversations.py`、`src/python_agent/core/session.py`、`src/python_agent/session.py`、`src/python_agent/bootstrap.py`、`src/python_agent/infrastructure/agent_home.py`。

- [x] 给 `test_attachment_store.py`、`test_conversations.py` 和 `test_managed_session.py` 增加测试。发送后改写或删除原文件，原会话仍读到精确快照；旧 JSONL 行无附件字段可打开；一次提交失败后的快照不会出现在历史；临时会话退出后只清理自己分配的存储；损坏或缺失的快照有清晰状态。
- [x] 定义 `AttachmentRef` 的内部字段 `attachment_id`、`name`、`kind`、`media_type`、`size`、`selected_range`。`PreparedAttachment` 提供引用元数据与已经验证的字节，PDF 的字节为带页码的 UTF-8 提取文本。引用通过服务层解析，路径由分配的 ID 和已验证的会话目录构造。
- [x] 实现 `AttachmentStore.write(prepared) -> AttachmentRef` 与 `AttachmentStore.read(ref) -> bytes`。写入用同目录临时文件原子发布；按会话定位并验证已有路径、字节长度及完整性。草稿的物理占用和临时快照有独立所有权。保存轮次时，在会话写锁内先使快照可读，再用现有 `save_turn` 顺序发布历史、上下文和元数据。失败只回收本次未被任何已提交记录引用的文件。
- [x] 将 `submit(query, *, attachments=())` 接入现有文本入口。正文保留独立的历史字段，新的附件引用按添加顺序成为同一用户消息的内容块。轮次记录增加可选附件元数据。继续支持文本字符串、旧保存会话和现有收到相同 `turn_id` 时的兼容规则。对终端传入的附件在模型请求前完成校验。
- [x] 将已保存轮次的发布结果传给终端草稿。覆盖「模型返回正文、保存失败」的情况，界面仍能显示回复和保存错误，草稿可重试。保留已提交轮次的行为和现有 `TurnResult` 文本调用兼容性。

```python
def test_attachment_snapshot_survives_source_edit(tmp_path, attachment_store, workspace):
    source = tmp_path / "notes.txt"
    source.write_text("before", encoding="utf-8")
    ref = attachment_store.write(load_file_attachment(workspace, "notes.txt"))
    source.write_text("after", encoding="utf-8")
    assert attachment_store.read(ref) == b"before"
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_attachment_store.py tests/mechanisms/test_conversations.py tests/integration/test_managed_session.py tests/core/test_session_handoff.py`。预期保存失败和并发写租约的原有回归通过，附件引用兼容旧会话。

## 任务 3 · 适配三种请求格式并验证真实模型路由

**文件**　新建 `src/python_agent/llm/attachment_input.py`、`tests/llm/test_attachment_input.py`。修改 `src/python_agent/llm/translate.py`、`src/python_agent/llm/responses_translate.py`、`src/python_agent/llm/anthropic.py`、`src/python_agent/llm/openai.py`、`src/python_agent/llm/responses.py`、`src/python_agent/bootstrap.py`、`src/python_agent/mechanisms/usage/recorder.py`。

- [x] 增加 SDK 请求捕获测试。对同一合成用户消息检验 OpenAI Responses 的 `input_text/input_image`、MiMo 的 `text/image` 以及 DeepSeek Flash 的 `text/image_url` 顺序与文件内容。覆盖 3 张图、文本和 PDF 混合输入、历史附件随着工具后续请求再次发送、目标不支持时网络调用数为 0。
- [x] 实现 `supports_image_input(protocol, base_url, model)`，按已知端点和实际请求模型验证四个目标模型，未知端点和 DeepSeek Pro 默认只收文本附件。每次请求根据 `RecoveryPolicy` 实际选到的模型复查能力。若防线拦截，返回可处理错误并保留草稿。
- [x] 实现 `materialize_attachments(messages, *, store, purpose)`。主请求从当前会话补全附件内容；其他用途只映射成附件名称和类型。编码生成临时请求数据，保证原消息对象及归档中保留轻量引用。预检和真实适配器共享上述校验。
- [x] Responses 保留有附件用户消息的同条内容列表；Chat Completions 在有图时生成列表，纯文本用现有表示；Anthropic 在传入 SDK 前把已准备的图片转成 `source.type="base64"`。覆盖既有 reasoning、工具调用与结果、`call_id`、OpenAI 专属代理和用量记录。拒绝无法映射的附件块，错误先于 SDK 出站。

```python
# 捕获后的三组核心断言，均使用模拟客户端。
assert [part["type"] for part in responses_payload["input"][-1]["content"]] == ["input_text", "input_image"]
assert anthropic_payload["messages"][-1]["content"][1]["source"]["type"] == "base64"
assert chat_payload["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/llm/test_attachment_input.py tests/llm/test_translate.py tests/llm/test_responses.py tests/llm/test_providers.py tests/test_model_profiles.py`。预期模拟检查覆盖四个模型和三种协议，未知能力明确阻止图片发送。

## 任务 4 · 连接普通终端和 Textual 的消息草稿

**文件**　新建 `src/python_agent/attachment_cli.py`、`tests/integration/test_attachment_cli.py`。修改 `src/python_agent/cli.py`、`src/python_agent/commands.py`、`src/python_agent/infrastructure/tui.py`、`src/python_agent/infrastructure/tui_console.py`，扩充 `tests/integration/test_terminal_tui.py`。

- [x] 在现有交互夹具上构建失败用例。依次添加三个剪贴板截图、输入空回车、执行 `/help`、移除一项、加入路径带空格的文件、发送正文。预期在正式发送前有 0 次模拟请求，模型收到指定顺序、大小、范围和附件。另测协议拒绝、中断、后端失败、成功清空、第四张图片保持前三项和外部绝对路径。
- [x] 建立全终端共用的 `AttachmentDraft`，只在真实提交普通消息成功完成后消耗。加入 `--list`、`--remove`、`--clear`、`--clipboard` 和范围参数解析。Windows 路径保留反斜杠和引号语义，参数只交给文件接口。临时管理状态独立于具体 `ActiveSession`，切换和重建后重刷目标模型与草稿。普通命令路径和空正文入口应在调用模型前拦截。
- [x] 测试 `/attach "logs/server error.log" --lines 120-180` 与 `/attach "docs/manual.pdf" --pages 3-5` 的首尾包含、范围冲突提示和预览。有范围的 PDF 即使总页数超过 20 页，也只按选区验证。选区包含 21 页时提示收窄范围。
- [x] Textual 把附件列表和截图动作绑定到聊天输入状态。默认 `Ctrl+Alt+V`，使用 `pyagent --tui --tui-clipboard-ctrl-v` 选择接管透传的 `Ctrl+V`。启用时分辨图片与文本。按截图键保留正文并保持输入焦点，审批弹窗或非聊天输入时不触发。终端和 TUI 入口使用同一文案和额度。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_attachment_cli.py tests/integration/test_terminal_tui.py tests/integration/test_cli.py`。预期命令和快捷键都进入同一草稿机制。无头用例使用假的 Clipboard reader。

## 任务 5 · 续接、历史重附与跨会话文本带入

**文件**　修改 `src/python_agent/session_cli.py`、`src/python_agent/model_cli.py`、`src/python_agent/context_cli.py`、`src/python_agent/mechanisms/context/rebuild.py`、`src/python_agent/mechanisms/context/compaction.py`、`src/python_agent/mechanisms/trace/privacy.py`、`src/python_agent/mechanisms/attachment_store.py`。覆盖 `tests/integration/test_attachment_cli.py`、`tests/integration/test_session_cli.py`、`tests/integration/test_model_switching.py`、`tests/integration/test_context_cli.py` 与 `tests/mechanisms/test_rebuild.py`。

- [x] 构造历史附件场景。用临时工作区保存一轮，原文件修改后退出并以 `--sessions continue` 回原模型，断言从快照读取。手动压缩挪走旧消息后，下一次请求不含旧图片，随后用 `/attach --reuse 4:2` 恢复同一附件。解析无效编号、快照缺失或图片能力变动均给出本地错误。
- [x] 将 `--reuse T:N` 接到当前会话的历史轮次和轮内序号。先定位提交完成的轮次，再用附件编号查询只读引用并加入草稿。历史显示附件名与状态。模型切换和重建选择问答时，预览展示原轮次附件名称或数量，产生的新会话起点依然只有已选问答正文。待发送的草稿保持当前终端的独立状态。
- [x] 在主请求前解析有效上下文中的引用。若快照缺失，展示轮次与附件编号让用户修复或明确同意本轮跳过。确认只改变本轮的请求副本，并覆盖其工具续轮；原历史能离线读，后续可修复重试。取消保留未提交的附件与正文。只有普通会话轮次报告完成后才发布历史。
- [x] 在摘要、目标和记忆入口先把附件映射到名称与类型，再调用既有辅助流程。归档和追踪检查无绝对源路径、附件字节或编码载荷。显式 `/compact` 移出旧消息后保留本地附件快照和历史引用。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_attachment_cli.py tests/integration/test_session_cli.py tests/integration/test_model_switching.py tests/integration/test_context_cli.py tests/mechanisms/test_rebuild.py tests/integration/test_session_trace.py`。预期原模型选择和旧历史兼容行为通过。

## 任务 6 · 离线验收、文档和交付

**文件**　新建 `docs/mechanisms/message_attachments.md`、`examples/message_attachments.py`。更新 `README.md`、`docs/environment/README.md`、`docs/verification.md`、`docs/progress/README.md` 和下一可用的交付记录。

- [x] 离线示例从仓库根运行，使用临时工作区、独立 Agent Home、合成日志、可解析 PDF、合成图片和模拟 SDK。脚本验证普通终端的一条消息带两张剪贴板图片加一张本地图，包含选定的日志或 PDF 页面；退出重新续接，再做一次文本带入的跨会话切换。
- [x] 在 Windows Terminal 1.25.3131.0 的原生 Windows 驱动和无头模式运行剪贴板场景。用测试数据与注入的界面事件核对 `Ctrl+Alt+V`、按钮、三图上限和可选 `Ctrl+V`。普通终端用模拟剪贴板验证 `/attach --clipboard`，两个入口均由模拟客户端捕获请求。
- [x] 普通终端实走本机系统剪贴板。用原生读取器把已有图片转成 PNG，确认模拟请求收到合格图像且系统剪贴板内容未改变。
- [x] 用原生 Textual 驱动从控制台输入队列送入终端按键序列。修正 `Ctrl+Alt+V` 在 Textual 中的规范绑定顺序，核对可选 `Ctrl+V` 的应用分流。
- [x] 物理键盘经 Windows Terminal 转发。用户在已授权的 DeepSeek Flash 真实验收中确认 `Ctrl+Alt+V` 粘贴截图成功，已校验原会话中的截图快照。仍可用 [手动离线用例](../../mechanisms/message_attachments.md#离线验收) 重复检查键位。
- [x] 运行下列定向组合并记录实际结果，按项目约定保留独立的用量和追踪测试。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_attachments.py tests/mechanisms/test_attachment_store.py tests/mechanisms/test_conversations.py tests/llm/test_attachment_input.py tests/llm/test_translate.py tests/llm/test_responses.py tests/integration/test_attachment_cli.py tests/integration/test_terminal_tui.py tests/integration/test_managed_session.py tests/integration/test_model_switching.py tests/integration/test_context_cli.py tests/integration/test_session_cli.py tests/integration/test_session_trace.py
.\.venv\Scripts\python.exe -m compileall -q src examples/message_attachments.py
.\.venv\Scripts\python.exe -m examples.message_attachments
git diff --check
```

- [x] 文档列明命令、格式、限额、保存与清理规则、截图快捷键条件、能力错误和恢复缺失附件的方法。交付进度使用本轮实际测试结果和未验收事项。

上一轮主回归 262 项通过、1 项跳过，补充回归 193 项通过。当前版本复跑本节指定组合 162 项通过、2 项跳过，独立用量及追踪组合 44 项通过。[验收详情](../../verification.md#终端消息附件2026-12-08)

## 真实 API 验收

- [x] 用户确认使用 DeepSeek Flash。以 `no-prompt` 运行临时工作区，用一条真实请求验证 PNG 和 PDF 选页文本，记录实际模型、协议、结果和用量。
- [x] 以同一 DeepSeek Flash 模型重开已保存会话，核对实体键盘粘贴截图、携带历史上下文续接和实际用量。第二条请求随原会话发出，两条请求的结果和用量已归档。 [真实验收记录](../../verification.md#deepseek-flash-真实-api-验收2026-12-08)
