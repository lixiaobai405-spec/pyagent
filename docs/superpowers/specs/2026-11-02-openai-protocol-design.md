# OpenAI 协议适配设计

- 日期：2026-11-02
- 状态：待评审
- 适用版本：python-agent 0.2.0 → 0.3.0
- 相关文件：`src/python_agent/config.py`、`llm/`、`bootstrap.py`、`tests/`、`docs/`

## 1. 背景与目标

当前项目只实现 Anthropic Messages 协议（`llm/anthropic.py`），接入其他供应商时必须依赖对方提供 Anthropic 兼容端点。目标是增加 OpenAI Chat Completions 协议适配，使同一套机制可以对接任意 OpenAI 兼容服务（OpenAI 官方、DeepSeek、Kimi、通义、vLLM、Ollama 等），并对 DeepSeek 的思考模式做专门处理。

**目标**

1. `MODEL_PROTOCOL=anthropic|openai` 切换协议，默认 `anthropic`，现有配置与行为完全不变。
2. 机制层（主循环、子 Agent、团队、工作流、记忆、Goal 判断器）零改动 —— 它们只依赖 `llm/client.py` 的 `ModelClient` 协议。
3. 双向翻译正确：内部 Anthropic 内容块 ⇄ OpenAI 消息结构，包括工具调用往返。
4. 离线单元测试覆盖翻译与适配器，真实联调仅作为人工验收步骤。

**非目标**

- 不实现流式输出（现有代码全部非流式）。
- 不实现多模态图片消息（现有工具不产生图片）。
- 不实现 Responses API（`/v1/responses`）。
- 不支持同一进程内热切换协议；协议在启动时确定。
- 不引入 `tool_choice`、`parallel_tool_calls` 等可选参数的控制项。

## 2. 决策记录

| 议题 | 结论 | 理由 |
| --- | --- | --- |
| 支持范围 | 通用 OpenAI 兼容 + DeepSeek 细节照顾 | 覆盖主流兼容服务，同时保证当前主用供应商可靠 |
| 切换方式 | 环境变量 `MODEL_PROTOCOL` | 单一真相源，行为可预测，不做隐式推断 |
| 变量命名 | 全部中立化 `LLM_*`，旧名作为别名 | 概念清晰，且现有 `.env` 不需要重写 |
| 思考内容 | 配置开关，默认保留并回传 | DeepSeek 带 `tools` 时缺失 `reasoning_content` 会 400 |
| 代码结构 | provider 注册表（静态字典） | 扩展点明确；普通导入，不涉及动态加载 |
| 验收 | 离线单测 + 真实 DeepSeek 联调 | 兼顾回归保护与真实兼容性 |

### 2.1 关于思考内容的更正

设计初期曾考虑「丢弃 `reasoning_content` 更安全」，该结论不成立。DeepSeek 文档明确：请求携带 `tools` 时，后续所有请求必须完整回传历史 `reasoning_content`，否则返回 400（[思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode)）。因此默认行为必须是**保留并回传**，关闭开关只适用于无工具请求或非 DeepSeek 服务。

## 3. 配置层（`config.py`）

```python
@dataclass(frozen=True)
class Settings:
    workspace: Path
    protocol: str = "anthropic"          # MODEL_PROTOCOL
    model: str = ""                       # LLM_MODEL | MODEL_ID
    api_key: str = ""                     # LLM_API_KEY | 当前协议的旧名（ANTHROPIC_API_KEY / OPENAI_API_KEY）
    auth_token: str = ""                  # LLM_AUTH_TOKEN | ANTHROPIC_AUTH_TOKEN（仅 protocol=anthropic）
    base_url: str | None = None           # LLM_BASE_URL | 当前协议的旧名（ANTHROPIC_BASE_URL / OPENAI_BASE_URL）
    fallback_model: str | None = None     # FALLBACK_MODEL_ID（不变）
    evaluator_model: str | None = None    # GOAL_EVALUATOR_MODEL_ID（不变）
    max_turns: int = 40
    goal_block_cap: int = 8
    api_timeout: float = 120
    enable_memory: bool = True
    keep_reasoning: bool = True           # LLM_KEEP_REASONING
```

**取值优先级**（`LLM_*` 最高，其次当前协议自己的旧名）。跨协议旧名不再作为兜底，避免把 A 厂商的凭据发往 B 厂商端点。

| 字段 | 1 | 2 |
| --- | --- | --- |
| `api_key` | `LLM_API_KEY` | `ANTHROPIC_API_KEY`（protocol=anthropic）/ `OPENAI_API_KEY`（protocol=openai） |
| `auth_token` | `LLM_AUTH_TOKEN` | `ANTHROPIC_AUTH_TOKEN`（仅 protocol=anthropic） |
| `base_url` | `LLM_BASE_URL` | `ANTHROPIC_BASE_URL` / `OPENAI_BASE_URL`（按协议） |
| `model` | `LLM_MODEL` | `MODEL_ID` |

进程环境变量仍然覆盖 `.env`（现有行为，`config.py:42`）。`base_url` 为空时交给 SDK 默认值（Anthropic 官方端点 / `https://api.openai.com/v1`）。

**校验**

- `protocol` 不属于 `{anthropic, openai}` → `ConfigError("MODEL_PROTOCOL 只能是 anthropic 或 openai")`。
- 凭据缺失或仍是示例值 → `ConfigError`，错误文案改为提及 `LLM_MODEL` 与 `LLM_API_KEY`，同时点名兼容旧名。
- `keep_reasoning` 解析为布尔，非法值 → `ConfigError`。

## 4. 翻译层（`llm/translate.py`）

三个纯函数，无 I/O、无状态，可完全离线测试。

### 4.1 工具 schema

```
内部  {"name","description","input_schema"}
产物  {"type":"function","function":{"name","description","parameters": input_schema}}
```

### 4.2 消息：内部 → OpenAI

| 内部形态 | 产物 |
| --- | --- |
| `user` + 字符串 | 一条 `{"role":"user","content":str}` |
| `user` + `[text...]` | 一条 user，文本拼接 |
| `user` + `[tool_result...]` | **拆成 N 条** `{"role":"tool","tool_call_id","content"}` |
| `user` + 混合块 | tool 消息在前、text 消息在后，保证 tool 紧邻 `assistant.tool_calls` |
| `assistant` + 字符串 | `{"role":"assistant","content":str}` |
| `assistant` + `[text, tool_use...]` | `content` + `tool_calls[]`，`arguments = json.dumps(input, ensure_ascii=False)` |
| `assistant` + `[thinking...]` | `keep_reasoning=True` 时写入 `reasoning_content`，否则丢弃 |
| 无 text 且无 tool_use 的 assistant | 跳过（OpenAI 不接受两者同时为空） |

`system` 非空时作为首条 `{"role":"system","content":system}` 注入；不使用 `developer` 角色，以兼容更多第三方服务。

`core/loop.py:32` 把本轮所有 `tool_result` 放进同一条 user 消息，因此「一条 user → N 条 tool」是必然存在的一对多拆分，不能只处理单工具场景。

### 4.3 响应：OpenAI → 内部

| OpenAI | 内部 |
| --- | --- |
| `choices[0].message.content` | `{"type":"text","text":...}`（空串不产出） |
| `choices[0].message.refusal` | 非空拒绝说明保留为内部 text，与普通正文共存 |
| `choices[0].message.tool_calls[i]` | `{"type":"tool_use","id","name","input":json.loads(arguments)}` |
| `choices[0].message.reasoning_content` | `{"type":"thinking","thinking":...}`（仅 `keep_reasoning`） |
| `finish_reason` | `stop → end_turn`、`tool_calls → tool_use`、`length → max_tokens`、`content_filter → end_turn` |
| `usage.prompt_tokens` / `completion_tokens` | `input_tokens` / `output_tokens` |

**两个刻意处理的边界**

补充：`content_filter` 没有可展示正文和拒绝说明时，生成明确过滤提示。仍使用 end_turn；allow 仅表示本轮结束，目标完成仍由 Goal 判断。

1. `finish_reason == "length"` 时丢弃 `tool_calls`：被截断的 `arguments` 是半个 JSON，解析必然失败；丢弃后 `core/loop.py:78-80` 的 8000 → 16000 升级逻辑可以正常接管。
2. `arguments` 解析失败（非截断场景）→ 抛 `ValueError`，由 `core/loop.py:64-72` 转为 `[Error]` 并保留会话，不做静默降级为 `{}`（避免工具拿错参数执行）。

## 5. 适配器（`llm/openai.py`）

```python
def create_client(settings):
    from openai import OpenAI
    return OpenAI(api_key=settings.api_key or settings.auth_token,
                  base_url=settings.base_url, timeout=settings.api_timeout, max_retries=0)

class OpenAIModel:
    def __init__(self, client, model_name, keep_reasoning=True): ...
    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        kwargs = {"model": model or self.model_name,
                  "messages": to_openai_messages(messages, system=system, keep_reasoning=self.keep_reasoning),
                  "max_tokens": max_tokens}
        if tools:
            kwargs["tools"] = to_openai_tools(tools)
        return from_openai_response(self._create(kwargs), keep_reasoning=self.keep_reasoning)
```

- `max_retries=0`：重试交由 `RecoveryPolicy` 统一管理，与 Anthropic 侧一致。
- `client.close()` 与 `core/session.py:80-81` 的 `owns_client` 生命周期兼容（`openai.OpenAI` 提供 `close()`）。
- **兼容垫片**：若服务端以 400 拒绝 `max_tokens` 并提示 `max_completion_tokens`，改用该参数名重试一次。仅重试一次，且把原始异常保留在日志类名中。用于兼容只接受 `max_completion_tokens` 的新版 OpenAI 模型，不改变 DeepSeek 路径。

## 6. 组装（`llm/providers.py` + `bootstrap.py`）

```python
@dataclass(frozen=True)
class Provider:
    create_client: Callable[[Settings], object]
    create_model: Callable[[object, Settings], ModelClient]

PROVIDERS = {
    "anthropic": Provider(create_anthropic_client, lambda c, s: AnthropicModel(c, s.model)),
    "openai": Provider(create_openai_client, lambda c, s: OpenAIModel(c, s.model, s.keep_reasoning)),
}

def provider_for(settings) -> Provider: ...   # 未知 protocol → ConfigError
```

`bootstrap.py:72-77` 改为：

```python
owns_client = client is None and model is None
if model is None:
    provider = provider_for(settings)
    if client is None:
        client = provider.create_client(settings)
    model = provider.create_model(client, settings)
```

注入语义保持不变：显式传入 `model` 时不创建客户端；只传 `client` 时用协议对应的模型类包装，且 `owns_client=False`。测试注入 `FakeModel`（`examples/_support.py:15`）的路径完全不受影响。

注册表是**静态字典 + 普通模块级导入**，不涉及 `importlib` 或动态查找，符合 `AGENTS.md` 的「禁止旧动态模块加载/模块全局状态注入」约束。

## 7. 错误与重试（`llm/recovery.py`）

判定改为协议无关，优先读异常属性而非字符串：

| 异常 | 归类 | 行为 |
| --- | --- | --- |
| `RateLimitError` / `status_code == 429` | limited | 指数退避重试（上限 3 次） |
| `OverloadedError` / `status_code == 529` | overloaded | 连续 2 次后降级到 `FALLBACK_MODEL_ID` |
| `InternalServerError` / `status_code in {500,502,503,504}` | overloaded | 同上 |
| `APIConnectionError` / `APITimeoutError` | limited | 仅重试，不降级 |
| 400 / 401 / 404 / `ValueError` | 不可重试 | 立即抛出 |

字符串匹配（`"ratelimit" in name`、`"529" in message`）保留为兜底，保证现有 `tests/core/test_recovery.py:8` 的行为不变。

`is_prompt_too_long_error` 增加特征串：`"maximum context length"`、`"reduce the length of the messages"`。现有 `"prompt" + "long"` 组合匹配不到 OpenAI/DeepSeek 的报错文案。

**行为变化**：网络抖动以前直接 `[Error]` 退出，改后会退避重试（最坏约 32 秒）。这是有意的可用性改进。

## 8. 测试策略

### 8.1 新增离线测试

| 文件 | 覆盖点 |
| --- | --- |
| `tests/llm/test_translate.py` | 工具 schema 转换；单/多 `tool_result` 一对多拆分及顺序；text+tool 混合时 tool 在前；`tool_use` → `tool_calls` 且 `arguments` 为 JSON 字符串；`thinking` 在 `keep_reasoning` 开/关下的差异；空 assistant 跳过；`finish_reason` 四种映射；`length` 截断丢弃 `tool_calls`；`arguments` 非法 → `ValueError`；`usage` 字段映射 |
| `tests/llm/test_openai_model.py` | 用假 client（`SimpleNamespace(chat=SimpleNamespace(completions=...))`）捕获请求体：首条为 system、tools 为 function 包装、`keep_reasoning=False` 时历史无 `reasoning_content`、`max_tokens` 透传、返回值字段正确；`max_tokens` 被拒后改用 `max_completion_tokens` 重试一次 |
| `tests/llm/test_providers.py` | `protocol=openai` 选中 `OpenAIModel`；未知协议抛 `ConfigError`；只注入 `client` 时 `owns_client=False` |
| `tests/integration/test_runtime.py`（扩展现有） | `MODEL_PROTOCOL` 解析与非法值；`LLM_API_KEY` 覆盖 `ANTHROPIC_API_KEY`；`protocol=openai` 时 `OPENAI_API_KEY` 优先；`LLM_KEEP_REASONING` 布尔解析 |

### 8.2 必须同步修改的现有测试

- `tests/integration/test_runtime.py:34`：断言 `ConfigError` 文案含 `MODEL_ID`，改为含 `LLM_MODEL`。
- `tests/integration/test_cli.py:9`、`tests/integration/test_examples.py:17`：过滤环境变量时，除 `ANTHROPIC_*` 与 `MODEL_ID` 外，还要滤掉 `LLM_*`、`OPENAI_*`、`MODEL_PROTOCOL`，否则开发者本机 `.env` 会污染测试。
- `tests/core/test_recovery.py`：新增 5xx 与连接错误用例，保留原有两条。

### 8.3 真实联调（人工，需显式授权）

```powershell
$env:MODEL_PROTOCOL="openai"
$env:LLM_BASE_URL="https://api.deepseek.com"
$env:LLM_MODEL="deepseek-flash"
$env:LLM_API_KEY="<key>"
.\.venv\Scripts\python.exe -m python_agent --no-memory --max-turns 6 "读取 README.md 前 10 行并总结"
```

通过标准：完成至少一次 `tool_use → tool_result` 往返；第二轮请求体携带 `reasoning_content`（否则会 400）；退出码 0。该步骤不在 `pytest` 中执行，不写入 CI。

## 9. 文档与示例

- `.env.example`：改为中立变量 + `MODEL_PROTOCOL` + 两种协议的示例块。
- `README.md`：「配置真实模型」一节增加协议选择说明与 DeepSeek OpenAI 模式示例。
- `docs/mechanisms/llm_protocol.md`：新增机制文档，说明两条协议路径、翻译规则与已知限制。
- `examples/openai_protocol.py`：离线示例，用假 client 打印翻译后的请求体，不联网；从项目根 `python -m examples.openai_protocol` 运行。
- `docs/architecture.md`：`llm/` 目录说明补一行。

## 10. 兼容性与回滚

- 不设置 `MODEL_PROTOCOL` 时行为与 0.2.0 完全一致；现有用户 `.env` 无需修改（旧名仍生效）。
- 回滚方式：删除 `MODEL_PROTOCOL`；如需彻底回退代码，`llm/openai.py`、`llm/translate.py`、`llm/providers.py` 为独立新增文件，删除后把 `bootstrap.py` 恢复为直接构造 `AnthropicModel` 即可。
- 新依赖：`openai`（`uv add openai`，同步更新 `uv.lock`）。若不想引入该依赖，可改用 `httpx2` 手写 POST，但需要自行处理错误分类，本设计不采用。

## 11. 已知限制

1. 仅使用 `max_tokens`；对只接受 `max_completion_tokens` 的模型靠一次重试兜底，仍不支持 `max_output_tokens` 等其它命名。
2. 无流式输出，长响应只能在结束后一次性返回。
3. 不支持图片/文档内容块。
4. `reasoning_content` 按 DeepSeek 约定处理；其它服务若使用不同字段名（如 `reasoning`）需要再适配。`protocol=openai` 且 `keep_reasoning=false` 时，DeepSeek 的带工具请求会 400，该组合只适用于无工具场景或非 DeepSeek 服务；启动时在控制台提示一次，不阻断。
5. 协议在进程启动时确定，`MODEL_PROTOCOL` 运行中修改不会生效，不能热切换。
6. 未暴露 `temperature`、`top_p`、`reasoning_effort`、`tool_choice` 等参数控制。

## 12. 验收标准

1. `.\.venv\Scripts\python.exe -m pytest -q` 全绿（含新增测试）。
2. `.\.venv\Scripts\python.exe -m compileall -q src` 无错误。
3. `.\.venv\Scripts\python.exe -m python_agent --demo` 仍输出 `OFFLINE DEMO: status=completed`（不引入网络依赖）。
4. 默认配置（不设 `MODEL_PROTOCOL`）下，配置解析结果与 0.2.0 一致。
5. 真实联调：DeepSeek OpenAI 端点完成一次带工具的往返，且第二轮请求包含历史 `reasoning_content`。
6. `tests/core/test_architecture.py` 仍通过（无动态导入、无模块级可变全局）。
