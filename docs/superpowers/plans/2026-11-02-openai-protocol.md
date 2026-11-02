# OpenAI 协议适配实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让项目同时支持 Anthropic Messages 与 OpenAI Chat Completions 两种协议，通过 `MODEL_PROTOCOL` 切换，机制层零改动。

**Architecture:** 在 `llm/` 下新增纯函数翻译层 `translate.py`、OpenAI 适配器 `openai.py`、静态注册表 `providers.py`；`bootstrap.py` 用注册表按 `settings.protocol` 组装。内部消息格式（Anthropic 内容块）保持不变，翻译只发生在适配器边界。

**Tech Stack:** Python 3.13、anthropic SDK 2.3.0、openai SDK（新增）、python-dotenv、pytest 9。

**Spec:** `docs/superpowers/specs/2026-11-02-openai-protocol-design.md`

**重要前提：** 本目录当前**不是 git 仓库**（`git rev-parse` 报 `not a git repository`）。Task 0 是可选步骤，需要用户明确授权后才能执行；若跳过 Task 0，请同样跳过后续所有 `git commit` 步骤。

**所有命令的工作目录：** `D:\codex-pj\python_agent\python_agent`，解释器一律用 `.\.venv\Scripts\python.exe`。

---

## 文件结构

| 文件 | 动作 | 职责 |
| --- | --- | --- |
| `src/python_agent/config.py` | 修改 | 协议选择、中立变量解析、`keep_reasoning` |
| `src/python_agent/llm/translate.py` | 新建 | 内部块 ⇄ OpenAI 结构的纯函数翻译 |
| `src/python_agent/llm/openai.py` | 新建 | OpenAI 客户端创建与 `complete()` 实现 |
| `src/python_agent/llm/providers.py` | 新建 | 静态注册表，按协议给出客户端/模型工厂 |
| `src/python_agent/llm/recovery.py` | 修改 | 协议无关的错误分类 |
| `src/python_agent/bootstrap.py` | 修改 | 用注册表接线 |
| `tests/test_config.py` | 新建 | 变量优先级与协议校验 |
| `tests/llm/test_translate.py` | 新建 | 翻译层单测 |
| `tests/llm/test_openai_model.py` | 新建 | 适配器请求/响应单测 |
| `tests/llm/test_providers.py` | 新建 | 注册表选择 |
| `tests/core/test_recovery.py` | 修改 | 5xx / 连接错误用例 |
| `tests/integration/test_cli.py` | 修改 | 环境变量隔离 |
| `tests/integration/test_examples.py` | 修改 | 环境变量隔离 |
| `examples/openai_protocol.py` | 新建 | 离线翻译演示 |
| `docs/mechanisms/llm_protocol.md` | 新建 | 机制说明 |
| `docs/architecture.md` | 修改 | `llm/` 说明补一行 |
| `.env.example` | 修改 | 中立变量与新协议示例 |
| `README.md` | 修改 | 协议配置说明 |
| `pyproject.toml` / `uv.lock` | 修改 | 新增 `openai` 依赖 |

---

## Task 0（可选，需授权）：建立版本控制基线

**Files:** 无代码改动。

- [ ] **Step 1: 确认仓库状态**

Run: `git rev-parse --is-inside-work-tree`
Expected: `fatal: not a git repository` —— 当前无版本控制。

- [ ] **Step 2: 向用户确认是否允许 `git init` 并提交基线**

若用户不同意，跳过本 Task，并在后续每个 Task 跳过 commit 步骤。

- [ ] **Step 3: 初始化并提交基线**

```bash
git init
git add -A
git commit -m "chore: baseline before OpenAI protocol adapter"
```

Expected: 提交成功，`.venv/`、`.env`、`build/` 因 `.gitignore` 未被纳入。

- [ ] **Step 4: 确认工作区干净**

Run: `git status --short`
Expected: 无输出。

---

## Task 1：配置层支持协议与中立变量

**Files:**
- Modify: `src/python_agent/config.py`
- Test: `tests/test_config.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_config.py
import pytest

from python_agent.config import ConfigError, Settings

ALIASES = ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_AUTH_TOKEN", "ANTHROPIC_API_KEY",
           "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "OPENAI_BASE_URL",
           "MODEL_ID", "MODEL_PROTOCOL", "LLM_KEEP_REASONING"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ALIASES:
        monkeypatch.delenv(name, raising=False)


def load(tmp_path, body):
    env = tmp_path / ".env"
    env.write_text(body, encoding="utf-8")
    return Settings.load(tmp_path, env)


def test_protocol_defaults_to_anthropic(tmp_path):
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\n").protocol == "anthropic"


def test_invalid_protocol_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        load(tmp_path, "MODEL_PROTOCOL=gemini\nMODEL_ID=m\nANTHROPIC_API_KEY=k\n")


def test_neutral_variables_win_over_legacy(tmp_path):
    settings = load(tmp_path, "LLM_MODEL=neutral\nLLM_API_KEY=neutral-key\nLLM_BASE_URL=https://x/v1\n"
                              "MODEL_ID=legacy\nANTHROPIC_API_KEY=legacy-key\nANTHROPIC_BASE_URL=https://y\n")
    assert (settings.model, settings.api_key, settings.base_url) == ("neutral", "neutral-key", "https://x/v1")


def test_openai_protocol_prefers_openai_legacy_names(tmp_path):
    settings = load(tmp_path, "MODEL_PROTOCOL=openai\nANTHROPIC_API_KEY=a-key\nOPENAI_API_KEY=o-key\n"
                              "ANTHROPIC_BASE_URL=https://a\nOPENAI_BASE_URL=https://o\nMODEL_ID=m\n")
    assert (settings.api_key, settings.base_url) == ("o-key", "https://o")


def test_keep_reasoning_defaults_to_true_and_parses_false(tmp_path):
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\n").keep_reasoning is True
    assert load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\nLLM_KEEP_REASONING=false\n").keep_reasoning is False


def test_invalid_keep_reasoning_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load(tmp_path, "MODEL_ID=m\nANTHROPIC_API_KEY=k\nLLM_KEEP_REASONING=maybe\n")


def test_missing_credentials_message_keeps_legacy_hint(tmp_path):
    with pytest.raises(ConfigError) as excinfo:
        Settings(workspace=tmp_path).validate()
    assert "MODEL_ID" in str(excinfo.value) and "LLM_MODEL" in str(excinfo.value)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_config.py -q`
Expected: FAIL，`AttributeError` 或 `TypeError`（`Settings` 尚无 `protocol`/`keep_reasoning`）。

- [ ] **Step 3: 重写 `src/python_agent/config.py`**

```python
"""Read one explicit dotenv file without changing the process environment."""

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import dotenv_values

PROTOCOLS = ("anthropic", "openai")
PLACEHOLDER_KEYS = {"your-api-key", "sk-ant-xxx"}
BOOLEANS = {"true": True, "1": True, "false": False, "0": False}


class ConfigError(ValueError):
    pass


CREDENTIAL_NAMES = {
    "anthropic": ("LLM_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"),
    "openai": ("LLM_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"),
}
BASE_URL_NAMES = {
    "anthropic": ("LLM_BASE_URL", "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL"),
    "openai": ("LLM_BASE_URL", "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"),
}
TOKEN_NAMES = ("LLM_AUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")
MODEL_NAMES = ("LLM_MODEL", "MODEL_ID")


@dataclass(frozen=True)
class Settings:
    workspace: Path
    protocol: str = "anthropic"
    model: str = ""
    api_key: str = field(default="", repr=False)
    auth_token: str = field(default="", repr=False)
    base_url: str | None = None
    fallback_model: str | None = None
    evaluator_model: str | None = None
    max_turns: int = 40
    goal_block_cap: int = 8
    api_timeout: float = 120
    enable_memory: bool = True
    keep_reasoning: bool = True

    def validate(self, *, require_credentials: bool = True) -> None:
        if not self.workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{self.workspace}")
        if self.protocol not in PROTOCOLS:
            raise ConfigError("MODEL_PROTOCOL 只能是 anthropic 或 openai")
        if self.max_turns < 1 or self.goal_block_cap < 1 or self.api_timeout <= 0:
            raise ConfigError("MAX_TURNS、GOAL_STOP_BLOCK_CAP 和 API_TIMEOUT 必须大于 0")
        if require_credentials and (not self.model or not (self.api_key or self.auth_token)):
            raise ConfigError("请在 .env 或环境变量中设置 LLM_MODEL（兼容 MODEL_ID）"
                              "和 LLM_API_KEY（兼容 ANTHROPIC_API_KEY / OPENAI_API_KEY / ANTHROPIC_AUTH_TOKEN）")
        if require_credentials and (self.api_key in PLACEHOLDER_KEYS or self.auth_token in PLACEHOLDER_KEYS
                                    or self.model == "your-model-id"):
            raise ConfigError("请将 .env 中的示例 API key 和模型名替换为你自己的配置")

    @classmethod
    def load(cls, workspace: Path, env_file: Path | None = None) -> "Settings":
        # Never search parents or expand ${...} using unrelated process secrets.
        values = dict(dotenv_values(env_file, interpolate=False)) if env_file and env_file.is_file() else {}
        values.update(os.environ)

        def pick(names):
            for name in names:
                found = values.get(name)
                if found:
                    return found
            return None

        def boolean(name, default):
            raw = str(values.get(name, default)).strip().lower()
            if raw not in BOOLEANS:
                raise ValueError(f"{name} must be true/false")
            return BOOLEANS[raw]

        protocol = str(pick(("MODEL_PROTOCOL",)) or "anthropic").strip().lower()
        if protocol not in PROTOCOLS:
            raise ConfigError("MODEL_PROTOCOL 只能是 anthropic 或 openai")
        try:
            return cls(
                workspace=workspace.resolve(), protocol=protocol,
                model=pick(MODEL_NAMES) or "",
                api_key=pick(CREDENTIAL_NAMES[protocol]) or "",
                auth_token=pick(TOKEN_NAMES) or "",
                base_url=pick(BASE_URL_NAMES[protocol]),
                fallback_model=pick(("FALLBACK_MODEL_ID",)),
                evaluator_model=pick(("GOAL_EVALUATOR_MODEL_ID",)),
                max_turns=int(pick(("MAX_TURNS",)) or 40),
                goal_block_cap=int(pick(("GOAL_STOP_BLOCK_CAP",)) or 8),
                api_timeout=float(pick(("API_TIMEOUT",)) or 120),
                enable_memory=boolean("ENABLE_MEMORY", "true"),
                keep_reasoning=boolean("LLM_KEEP_REASONING", "true"),
            )
        except (ValueError, TypeError) as exc:
            if isinstance(exc, ConfigError):
                raise
            raise ConfigError("配置格式错误，请检查轮数、超时和 ENABLE_MEMORY / LLM_KEEP_REASONING") from exc
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_config.py tests/integration/test_runtime.py tests/integration/test_cli.py -q`
Expected: 全部 PASS（`test_runtime.py` 现有的优先级用例仍应通过，因为 `ANTHROPIC_API_KEY` / `MODEL_ID` 仍是有效别名）。

- [ ] **Step 5: 提交**

```bash
git add src/python_agent/config.py tests/test_config.py
git commit -m "feat(config): add protocol selection and neutral LLM_* variables"
```

---

## Task 2：翻译层（工具 schema + 基础消息）

**Files:**
- Create: `src/python_agent/llm/translate.py`
- Test: `tests/llm/test_translate.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/llm/test_translate.py
import json

import pytest

from python_agent.llm.translate import to_openai_messages, to_openai_tools


def test_tool_schema_is_wrapped_as_function():
    tools = [{"name": "read_file", "description": "读文件",
              "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}]
    assert to_openai_tools(tools) == [{
        "type": "function",
        "function": {"name": "read_file", "description": "读文件",
                     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    }]


def test_system_prompt_becomes_first_message():
    messages = to_openai_messages([{"role": "user", "content": "hi"}], system="be brief")
    assert messages == [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


def test_empty_system_is_not_sent():
    assert to_openai_messages([{"role": "user", "content": "hi"}]) == [{"role": "user", "content": "hi"}]


def test_text_blocks_are_joined():
    messages = to_openai_messages([{"role": "user", "content": [{"type": "text", "text": "a"},
                                                               {"type": "text", "text": "b"}]}])
    assert messages == [{"role": "user", "content": "ab"}]


def test_assistant_tool_use_becomes_tool_calls():
    messages = to_openai_messages([
        {"role": "user", "content": "read"},
        {"role": "assistant", "content": [{"type": "text", "text": "好"},
                                          {"type": "tool_use", "id": "c1", "name": "read_file",
                                           "input": {"path": "a.txt"}}]},
    ])
    assert messages[1] == {
        "role": "assistant", "content": "好",
        "tool_calls": [{"id": "c1", "type": "function",
                        "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"}, ensure_ascii=False)}}],
    }


def test_assistant_with_only_tool_use_has_null_content():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "t", "input": {}}]},
    ])
    assert messages[0]["content"] is None and messages[0]["tool_calls"][0]["id"] == "c1"


def test_empty_assistant_message_is_skipped():
    assert to_openai_messages([{"role": "assistant", "content": []}]) == []


def test_thinking_is_dropped_by_default():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "推理"},
                                          {"type": "text", "text": "答"}]},
    ], keep_reasoning=False)
    assert messages == [{"role": "assistant", "content": "答"}]


def test_thinking_is_replayed_when_enabled():
    messages = to_openai_messages([
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "推理"},
                                          {"type": "text", "text": "答"}]},
    ], keep_reasoning=True)
    assert messages == [{"role": "assistant", "content": "答", "reasoning_content": "推理"}]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_translate.py -q`
Expected: FAIL，`ModuleNotFoundError: python_agent.llm.translate`。

- [ ] **Step 3: 创建 `src/python_agent/llm/translate.py`**

```python
"""内部内容块与 OpenAI Chat Completions 结构之间的纯函数翻译，不做 I/O。"""

import json

TEXT = "text"
TOOL_USE = "tool_use"
THINKING = "thinking"


def to_openai_tools(tools) -> list[dict]:
    return [{"type": "function",
             "function": {"name": tool["name"],
                          "description": tool.get("description", ""),
                          "parameters": tool.get("input_schema") or {"type": "object", "properties": {}}}}
            for tool in tools or []]


def _blocks(content) -> list[dict]:
    return [block for block in content or [] if isinstance(block, dict)]


def _text_of(blocks) -> str:
    return "".join(str(block.get("text", "")) for block in blocks if block.get("type") == TEXT)


def _assistant_message(blocks, keep_reasoning):
    text = _text_of(blocks)
    calls = [{"id": block.get("id"), "type": "function",
              "function": {"name": block.get("name"),
                           "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False)}}
             for block in blocks if block.get("type") == TOOL_USE]
    if not text and not calls:
        return None
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = calls
    reasoning = "".join(str(block.get("thinking", "")) for block in blocks if block.get("type") == THINKING)
    if keep_reasoning and reasoning:
        message["reasoning_content"] = reasoning
    return message


def to_openai_messages(messages, *, system: str = "", keep_reasoning: bool = True) -> list[dict]:
    result = [{"role": "system", "content": system}] if system else []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if isinstance(content, str):
            if content:
                result.append({"role": role, "content": content})
            continue
        blocks = _blocks(content)
        if role == "assistant":
            converted = _assistant_message(blocks, keep_reasoning)
            if converted:
                result.append(converted)
            continue
        text = _text_of(blocks)
        if text:
            result.append({"role": "user", "content": text})
    return result
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_translate.py -q`
Expected: 9 passed。

- [ ] **Step 5: 提交**

```bash
git add src/python_agent/llm/translate.py tests/llm/test_translate.py
git commit -m "feat(llm): add OpenAI message translation layer"
```

---

## Task 3：翻译层（多 tool_result 拆分 + 响应方向）

**Files:**
- Modify: `src/python_agent/llm/translate.py`
- Test: `tests/llm/test_translate.py`（追加）

- [ ] **Step 1: 追加失败测试**

先把 `tests/llm/test_translate.py` 顶部的导入改为：

```python
from python_agent.llm.translate import (from_openai_response, to_openai_messages,
                                        to_openai_tools)
```

然后在文件末尾追加：

```python
def test_multiple_tool_results_split_into_separate_messages():
    messages = to_openai_messages([
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "c1", "name": "a", "input": {}},
            {"type": "tool_use", "id": "c2", "name": "b", "input": {}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": "one"},
            {"type": "tool_result", "tool_use_id": "c2", "content": "two"}]},
    ])
    assert messages[1] == {"role": "tool", "tool_call_id": "c1", "content": "one"}
    assert messages[2] == {"role": "tool", "tool_call_id": "c2", "content": "two"}


def test_tool_results_come_before_text_blocks():
    messages = to_openai_messages([
        {"role": "user", "content": [{"type": "text", "text": "补充说明"},
                                     {"type": "tool_result", "tool_use_id": "c1", "content": "out"}]},
    ])
    assert [message["role"] for message in messages] == ["tool", "user"]
    assert messages[1]["content"] == "补充说明"


def test_tool_result_with_text_blocks_inside_is_flattened():
    messages = to_openai_messages([
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1",
                                      "content": [{"type": "text", "text": "line1"},
                                                  {"type": "text", "text": "line2"}]}]},
    ])
    assert messages == [{"role": "tool", "tool_call_id": "c1", "content": "line1line2"}]


def test_response_maps_text_tool_calls_and_usage():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="tool_calls", message=NS(
        content="思考后调用", reasoning_content="内部推理",
        tool_calls=[NS(id="c1", function=NS(name="read_file", arguments='{"path": "a.txt"}'))]))],
        usage=NS(prompt_tokens=11, completion_tokens=7))
    result = from_openai_response(response, keep_reasoning=True)
    assert result.stop_reason == "tool_use"
    assert (result.input_tokens, result.output_tokens) == (11, 7)
    assert [block["type"] for block in result.content] == ["thinking", "text", "tool_use"]
    assert result.tool_calls[0].input == {"path": "a.txt"}


def test_response_drops_reasoning_when_disabled():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="stop", message=NS(content="答", reasoning_content="推理"))],
                  usage=NS(prompt_tokens=1, completion_tokens=1))
    assert [block["type"] for block in from_openai_response(response, keep_reasoning=False).content] == ["text"]


@pytest.mark.parametrize("finish,expected", [("stop", "end_turn"), ("tool_calls", "tool_use"),
                                             ("length", "max_tokens"), ("content_filter", "end_turn")])
def test_finish_reason_mapping(finish, expected):
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason=finish, message=NS(content="x"))],
                  usage=NS(prompt_tokens=1, completion_tokens=1))
    assert from_openai_response(response).stop_reason == expected


def test_truncated_tool_calls_are_dropped():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="length", message=NS(
        content="写到一半", tool_calls=[NS(id="c1", function=NS(name="write", arguments='{"pa'))]))],
        usage=NS(prompt_tokens=1, completion_tokens=1))
    result = from_openai_response(response)
    assert result.stop_reason == "max_tokens" and result.tool_calls == []


def test_invalid_arguments_raise_value_error():
    from types import SimpleNamespace as NS
    response = NS(choices=[NS(finish_reason="tool_calls", message=NS(
        content=None, tool_calls=[NS(id="c1", function=NS(name="write", arguments="not json"))]))],
        usage=NS(prompt_tokens=1, completion_tokens=1))
    with pytest.raises(ValueError, match="JSON"):
        from_openai_response(response)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_translate.py -q`
Expected: FAIL，`ImportError: cannot import name 'from_openai_response'`（Task 2 只实现了工具与基础消息）。

- [ ] **Step 3: 补全 `translate.py`（三处改动）**

改动 A —— 文件顶部替换为：

```python
"""内部内容块与 OpenAI Chat Completions 结构之间的纯函数翻译，不做 I/O。"""

import json

from ..core.models import ModelResponse

TEXT = "text"
TOOL_USE = "tool_use"
TOOL_RESULT = "tool_result"
THINKING = "thinking"
STOP_REASONS = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens",
                "content_filter": "end_turn"}
```

改动 B —— 在 `to_openai_messages` 的 assistant 分支 `continue` 之后、`text = _text_of(blocks)` 之前插入：

```python
        result.extend({"role": "tool", "tool_call_id": block.get("tool_use_id"),
                       "content": _tool_output(block.get("content"))}
                      for block in blocks if block.get("type") == TOOL_RESULT)
```

改动 C —— 在文件末尾追加：

```python
def _tool_output(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return _text_of([block for block in content if isinstance(block, dict)])
    return "" if content is None else str(content)


def _arguments(raw):
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"tool arguments 不是合法 JSON：{str(raw)[:80]}") from exc
    return value if isinstance(value, dict) else {"value": value}


def from_openai_response(response, *, keep_reasoning: bool = True) -> ModelResponse:
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise ValueError("OpenAI response 没有 choices")
    choice = choices[0]
    message = getattr(choice, "message", None)
    finish = getattr(choice, "finish_reason", "stop") or "stop"
    blocks = []
    reasoning = getattr(message, "reasoning_content", None)
    if keep_reasoning and reasoning:
        blocks.append({"type": THINKING, "thinking": reasoning})
    text = getattr(message, "content", None)
    if text:
        blocks.append({"type": TEXT, "text": text})
    if finish != "length":  # 截断的 arguments 不是合法 JSON，交给 max_tokens 升级逻辑重来
        blocks.extend({"type": TOOL_USE, "id": getattr(call, "id", None),
                       "name": getattr(getattr(call, "function", None), "name", None),
                       "input": _arguments(getattr(getattr(call, "function", None), "arguments", None))}
                      for call in getattr(message, "tool_calls", None) or [])
    usage = getattr(response, "usage", None)
    return ModelResponse(blocks, STOP_REASONS.get(finish, "end_turn"),
                         getattr(usage, "prompt_tokens", 0) or 0,
                         getattr(usage, "completion_tokens", 0) or 0)
```

- [ ] **Step 4: 运行全部翻译测试**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_translate.py -q`
Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add src/python_agent/llm/translate.py tests/llm/test_translate.py
git commit -m "test(llm): cover multi tool_result split and response mapping"
```

---

## Task 4：OpenAI 适配器

**Files:**
- Create: `src/python_agent/llm/openai.py`
- Modify: `pyproject.toml`、`uv.lock`
- Test: `tests/llm/test_openai_model.py`（新建）

- [ ] **Step 1: 添加依赖**

Run: `uv add openai`
Expected: `pyproject.toml` 的 `dependencies` 增加 `openai>=...`，`uv.lock` 更新，`.venv` 安装成功。

验证：`.\.venv\Scripts\python.exe -c "import openai; print(openai.__version__)"`
Expected: 打印版本号。

- [ ] **Step 2: 写失败测试**

```python
# tests/llm/test_openai_model.py
from types import SimpleNamespace as NS

import pytest

from python_agent.llm.openai import OpenAIModel


class FakeCompletions:
    def __init__(self, response, error=None):
        self.response, self.error, self.captured = response, error, []

    def create(self, **kwargs):
        self.captured.append(kwargs)
        if self.error is not None and len(self.captured) == 1:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, completions):
        self.chat = NS(completions=completions)


def reply(text="ok"):
    return NS(choices=[NS(finish_reason="stop", message=NS(content=text))],
              usage=NS(prompt_tokens=3, completion_tokens=2))


def test_request_carries_system_tools_and_max_tokens():
    completions = FakeCompletions(reply())
    model = OpenAIModel(FakeClient(completions), "m")
    model.complete([{"role": "user", "content": "hi"}], system="sys",
                   tools=[{"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}],
                   max_tokens=123)
    params = completions.captured[0]
    assert params["model"] == "m"
    assert params["max_tokens"] == 123
    assert params["messages"][0] == {"role": "system", "content": "sys"}
    assert params["tools"][0]["type"] == "function"


def test_tools_key_absent_when_no_tools():
    completions = FakeCompletions(reply())
    OpenAIModel(FakeClient(completions), "m").complete([{"role": "user", "content": "hi"}])
    assert "tools" not in completions.captured[0]


def test_reasoning_is_not_replayed_when_disabled():
    completions = FakeCompletions(reply())
    model = OpenAIModel(FakeClient(completions), "m", keep_reasoning=False)
    model.complete([{"role": "assistant", "content": [{"type": "thinking", "thinking": "t"},
                                                      {"type": "text", "text": "x"}]}])
    assert "reasoning_content" not in completions.captured[0]["messages"][0]


def test_returns_model_response():
    result = OpenAIModel(FakeClient(FakeCompletions(reply("done"))), "m").complete([])
    assert result.text == "done" and result.stop_reason == "end_turn"
    assert (result.input_tokens, result.output_tokens) == (3, 2)


def test_max_tokens_is_retried_as_max_completion_tokens():
    error = RuntimeError("Unsupported parameter: 'max_tokens' is not supported. Use 'max_completion_tokens' instead.")
    completions = FakeCompletions(reply(), error=error)
    result = OpenAIModel(FakeClient(completions), "m").complete([], max_tokens=99)
    assert result.text == "ok"
    assert "max_tokens" not in completions.captured[1]
    assert completions.captured[1]["max_completion_tokens"] == 99


def test_unrelated_error_is_raised():
    completions = FakeCompletions(reply(), error=ValueError("boom"))
    with pytest.raises(ValueError, match="boom"):
        OpenAIModel(FakeClient(completions), "m").complete([])
```

- [ ] **Step 3: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_openai_model.py -q`
Expected: FAIL，`ModuleNotFoundError: python_agent.llm.openai`。

- [ ] **Step 4: 创建 `src/python_agent/llm/openai.py`**

```python
"""OpenAI Chat Completions 协议适配：认证与线上格式只在此处处理。"""

from .translate import from_openai_response, to_openai_messages, to_openai_tools


def create_client(settings):
    from openai import OpenAI
    credential = settings.api_key or settings.auth_token
    return OpenAI(api_key=credential, base_url=settings.base_url,
                  timeout=settings.api_timeout, max_retries=0)


class OpenAIModel:
    def __init__(self, client, model_name, keep_reasoning=True):
        self.client = client
        self.model_name = model_name
        self.keep_reasoning = keep_reasoning

    def _create(self, params):
        try:
            return self.client.chat.completions.create(**params)
        except Exception as exc:
            if "max_completion_tokens" not in str(exc):
                raise
            retry = {key: value for key, value in params.items() if key != "max_tokens"}
            retry["max_completion_tokens"] = params["max_tokens"]
            return self.client.chat.completions.create(**retry)

    def complete(self, messages, *, system="", tools=None, max_tokens=8000, model=None):
        params = {"model": model or self.model_name,
                  "messages": to_openai_messages(messages, system=system, keep_reasoning=self.keep_reasoning),
                  "max_tokens": max_tokens}
        if tools:
            params["tools"] = to_openai_tools(tools)
        return from_openai_response(self._create(params), keep_reasoning=self.keep_reasoning)
```

- [ ] **Step 5: 运行测试确认通过**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_openai_model.py -q`
Expected: 6 passed。

- [ ] **Step 6: 提交**

```bash
git add src/python_agent/llm/openai.py tests/llm/test_openai_model.py pyproject.toml uv.lock
git commit -m "feat(llm): add OpenAI chat completions adapter"
```

---

## Task 5：协议注册表与接线

**Files:**
- Create: `src/python_agent/llm/providers.py`
- Modify: `src/python_agent/bootstrap.py:14`、`src/python_agent/bootstrap.py:72-77`
- Test: `tests/llm/test_providers.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/llm/test_providers.py
import pytest

from python_agent.config import ConfigError, Settings
from python_agent.llm.anthropic import AnthropicModel
from python_agent.llm.openai import OpenAIModel
from python_agent.llm.providers import provider_for


class StubClient:
    def close(self):
        pass


def settings(tmp_path, **overrides):
    values = {"workspace": tmp_path, "model": "m", "api_key": "k"}
    values.update(overrides)
    return Settings(**values)


def test_anthropic_is_the_default_provider(tmp_path):
    provider = provider_for(settings(tmp_path))
    assert isinstance(provider.create_model(StubClient(), settings(tmp_path)), AnthropicModel)


def test_openai_provider_builds_openai_model(tmp_path):
    current = settings(tmp_path, protocol="openai", keep_reasoning=False)
    model = provider_for(current).create_model(StubClient(), current)
    assert isinstance(model, OpenAIModel) and model.keep_reasoning is False


def test_unknown_protocol_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="MODEL_PROTOCOL"):
        provider_for(settings(tmp_path, protocol="gemini"))
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_providers.py -q`
Expected: FAIL，`ModuleNotFoundError: python_agent.llm.providers`。

- [ ] **Step 3: 创建 `src/python_agent/llm/providers.py`**

```python
"""协议注册表：静态字典 + 普通导入，不做动态模块查找。"""

from dataclasses import dataclass
from typing import Callable

from ..config import ConfigError, Settings
from .anthropic import AnthropicModel, create_client as create_anthropic_client
from .client import ModelClient
from .openai import OpenAIModel, create_client as create_openai_client


@dataclass(frozen=True)
class Provider:
    create_client: Callable[[Settings], object]
    create_model: Callable[[object, Settings], ModelClient]


PROVIDERS = {
    "anthropic": Provider(create_anthropic_client,
                          lambda client, settings: AnthropicModel(client, settings.model)),
    "openai": Provider(create_openai_client,
                       lambda client, settings: OpenAIModel(client, settings.model, settings.keep_reasoning)),
}


def provider_for(settings) -> Provider:
    try:
        return PROVIDERS[settings.protocol]
    except KeyError as exc:
        raise ConfigError("MODEL_PROTOCOL 只能是 anthropic 或 openai") from exc
```

- [ ] **Step 4: 修改 `bootstrap.py`**

第 14 行删除：

```python
from .llm.anthropic import AnthropicModel, create_client
```

替换为：

```python
from .llm.providers import provider_for
```

第 72-77 行的 `create_components` 开头改为：

```python
def create_components(settings, *, client=None, model=None, evaluator=None):
    settings.validate(require_credentials=client is None and model is None)
    owns_client = client is None and model is None
    if model is None:
        provider = provider_for(settings)
        if client is None:
            client = provider.create_client(settings)
        model = provider.create_model(client, settings)
    root = settings.workspace.resolve()
```

- [ ] **Step 5: 运行相关测试**

Run: `.\.venv\Scripts\python.exe -m pytest tests/llm/test_providers.py tests/integration/test_session.py tests/core/test_loop.py -q`
Expected: 全部 PASS（`test_session.py` 使用注入的 `FakeClient`，走 `provider.create_model` 分支）。

- [ ] **Step 6: 提交**

```bash
git add src/python_agent/llm/providers.py src/python_agent/bootstrap.py tests/llm/test_providers.py
git commit -m "feat(bootstrap): select model provider by protocol registry"
```

---

## Task 6：协议无关的错误分类

**Files:**
- Modify: `src/python_agent/llm/recovery.py`
- Test: `tests/core/test_recovery.py`（追加）

- [ ] **Step 1: 追加失败测试**

```python
def test_internal_server_error_degrades_to_fallback():
    calls = []

    class InternalServerError(Exception):
        status_code = 503

    responses = iter([InternalServerError("boom"), InternalServerError("boom"), "success"])

    def operation(name):
        calls.append(name)
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    assert RecoveryPolicy("fallback", sleep=lambda _: None).call(operation, RecoveryState("primary")) == "success"
    assert calls == ["primary", "primary", "fallback"]


def test_connection_error_is_retried_without_degrade():
    calls = []

    class APIConnectionError(Exception):
        pass

    responses = iter([APIConnectionError("net"), "success"])

    def operation(name):
        calls.append(name)
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    assert RecoveryPolicy("fallback", sleep=lambda _: None).call(operation, RecoveryState("primary")) == "success"
    assert calls == ["primary", "primary"]


def test_max_retries_is_reported():
    class APIConnectionError(Exception):
        pass

    with pytest.raises(RuntimeError, match="Max retries"):
        RecoveryPolicy(sleep=lambda _: None).call(
            lambda name: (_ for _ in ()).throw(APIConnectionError("net")), RecoveryState("primary"))


def test_context_length_error_is_detected():
    from python_agent.llm.recovery import is_prompt_too_long_error
    assert is_prompt_too_long_error(ValueError("This model's maximum context length is 4096 tokens")) is True
    assert is_prompt_too_long_error(ValueError("Please reduce the length of the messages")) is True
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/core/test_recovery.py -q`
Expected: 新增用例 FAIL（`APIConnectionError` 未被重试；上下文文案未识别）。

- [ ] **Step 3: 重写 `src/python_agent/llm/recovery.py` 的判定部分**

```python
"""可恢复的模型错误：重试状态属于一次执行，不属于全局模块。"""

from dataclasses import dataclass
import random
import time

OVERLOAD_STATUS = {500, 502, 503, 504, 529}
OVERLOAD_NAMES = {"overloadederror", "internalservererror", "serviceunavailableerror"}
CONNECTION_NAMES = {"apiconnectionerror", "apitimeouterror", "connecterror", "readtimeout"}
LONG_CONTEXT_HINTS = ("maximum context length", "reduce the length of the messages",
                      "context_length_exceeded", "max_context_window")


@dataclass
class RecoveryState:
    current_model: str
    has_escalated: bool = False
    recovery_count: int = 0
    consecutive_529: int = 0
    has_attempted_reactive_compact: bool = False


def is_prompt_too_long_error(error):
    message = str(error).lower()
    return (("prompt" in message and "long" in message)
            or any(hint in message for hint in LONG_CONTEXT_HINTS))


def classify(error):
    """返回 (是否可重试, 是否按过载处理)；优先读 status_code，字符串匹配只作兜底。"""
    name = type(error).__name__.lower()
    message = str(error).lower()
    status = getattr(error, "status_code", None)
    status = status if isinstance(status, int) else None
    limited = status == 429 or "ratelimit" in name or "429" in message
    overloaded = (status in OVERLOAD_STATUS or name in OVERLOAD_NAMES
                  or "overloaded" in name or "overloaded" in message or "529" in message)
    connection = name in CONNECTION_NAMES
    return limited or overloaded or connection, overloaded


class RecoveryPolicy:
    def __init__(self, fallback_model=None, max_retries=3, sleep=time.sleep):
        self.fallback_model = fallback_model
        self.max_retries = max_retries
        self.sleep = sleep

    def call(self, operation, state):
        for attempt in range(self.max_retries):
            try:
                response = operation(state.current_model)
                state.consecutive_529 = 0
                return response
            except Exception as exc:
                retryable, overloaded = classify(exc)
                if not retryable:
                    raise
                if overloaded:
                    state.consecutive_529 += 1
                    if state.consecutive_529 >= 2 and self.fallback_model:
                        state.current_model = self.fallback_model
                        state.consecutive_529 = 0
                base = min(0.5 * 2 ** attempt, 32)
                self.sleep(base + random.uniform(0, base * 0.25))
        raise RuntimeError(f"Max retries ({self.max_retries}) exceeded")
```

- [ ] **Step 4: 运行测试确认通过**

Run: `.\.venv\Scripts\python.exe -m pytest tests/core/test_recovery.py -q`
Expected: 6 passed（含原有 2 条）。

- [ ] **Step 5: 提交**

```bash
git add src/python_agent/llm/recovery.py tests/core/test_recovery.py
git commit -m "feat(llm): classify retryable errors by status code"
```

---

## Task 7：测试环境隔离

**Files:**
- Create: `tests/integration/conftest.py`
- Modify: `tests/integration/test_cli.py:8-9`
- Modify: `tests/integration/test_examples.py:17`

**背景**：本机 `NO_PROXY` 中含带方括号的 IPv6 条目 `[::1]`，`httpx2` 会把它解析成 `all://[::1]` 代理挂载并抛 `InvalidURL: Invalid port: ':1]'`，导致任何构造真实 SDK 客户端的测试失败。该值由宿主进程注入，无法从命令行清理，只能在测试进程内隔离。

- [ ] **Step 1: 新建 `tests/integration/conftest.py`**

```python
"""隔离宿主环境里的畸形代理配置，避免无关测试因 httpx 解析失败。"""

import os

import pytest


def _clean_no_proxy(raw):
    return ",".join(part for part in raw.split(",") if part and "[" not in part)


@pytest.fixture(autouse=True)
def clean_proxy_env(monkeypatch):
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if raw:
            monkeypatch.setenv(name, _clean_no_proxy(raw))
```

- [ ] **Step 2: 修改 `test_cli.py`**

```python
ENV_PREFIXES = ("ANTHROPIC_", "OPENAI_", "LLM_", "MODEL_")


def run(*args, cwd):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(ENV_PREFIXES) and key != "MODEL_ID"}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, "-m", "python_agent", *args], cwd=cwd,
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
```

- [ ] **Step 3: 修改 `test_examples.py`**

```python
ENV_PREFIXES = ("ANTHROPIC_", "OPENAI_", "LLM_", "MODEL_")


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(ENV_PREFIXES) and k != "MODEL_ID"}
```

并把第 17 行改为 `env = clean_env()`。

- [ ] **Step 4: 运行测试**

Run: `.\.venv\Scripts\python.exe -m pytest tests/integration -q`
Expected: 全部 PASS，包括此前因 `NO_PROXY` 失败的 `test_real_sdk_constructor_uses_exactly_one_explicit_credential` 三条。

- [ ] **Step 5: 提交**

```bash
git add tests/integration/conftest.py tests/integration/test_cli.py tests/integration/test_examples.py
git commit -m "test: isolate LLM_* env and malformed proxy settings"
```

---

## Task 8：文档与离线示例

**Files:**
- Modify: `.env.example`、`README.md`、`docs/architecture.md`
- Create: `docs/mechanisms/llm_protocol.md`、`examples/openai_protocol.py`

- [ ] **Step 1: 重写 `.env.example`**

```dotenv
# 协议选择：anthropic（默认）或 openai。
# MODEL_PROTOCOL=anthropic

# 中立变量（推荐）；旧名 MODEL_ID / ANTHROPIC_* / OPENAI_* 仍可继续使用。
LLM_MODEL=your-model-id
LLM_API_KEY=your-api-key
# LLM_BASE_URL=https://your-provider.example/v1
# LLM_AUTH_TOKEN=your-auth-token

# Anthropic 兼容端点示例（DeepSeek）：
# LLM_BASE_URL=https://api.deepseek.com/anthropic
# LLM_MODEL=deepseek-flash

# OpenAI 兼容端点示例（DeepSeek）：
# MODEL_PROTOCOL=openai
# LLM_BASE_URL=https://api.deepseek.com
# LLM_MODEL=deepseek-flash

# 思考内容：DeepSeek 带工具时必须回传，默认 true，勿在需要工具调用时关闭。
# LLM_KEEP_REASONING=true

# FALLBACK_MODEL_ID=your-fallback-model
# GOAL_EVALUATOR_MODEL_ID=your-smaller-model
MAX_TURNS=40
GOAL_STOP_BLOCK_CAP=8
API_TIMEOUT=120
# 关闭后不自动提取/检索长期记忆，可避免辅助模型调用。
ENABLE_MEMORY=true
```

- [ ] **Step 2: 创建 `examples/openai_protocol.py`**

```python
"""离线演示 OpenAI 协议的消息翻译：不联网、不需要凭据。"""

from types import SimpleNamespace as NS

from python_agent.llm.openai import OpenAIModel


class FakeCompletions:
    def __init__(self):
        self.captured = None

    def create(self, **kwargs):
        self.captured = kwargs
        return NS(choices=[NS(finish_reason="tool_calls", message=NS(
                    content=None, reasoning_content="需要先读取文件",
                    tool_calls=[NS(id="call_1", function=NS(name="read_file",
                                                            arguments='{"path": "README.md"}'))]))],
                  usage=NS(prompt_tokens=12, completion_tokens=8))


class FakeClient:
    def __init__(self):
        self.chat = NS(completions=FakeCompletions())


def main():
    client = FakeClient()
    model = OpenAIModel(client, "demo-model")
    history = [
        {"role": "user", "content": "读一下 README"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1",
                                           "name": "read_file", "input": {"path": "README.md"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1",
                                      "content": "# Python Agent"}]},
    ]
    tools = [{"name": "read_file", "description": "读文件",
              "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                               "required": ["path"]}}]
    response = model.complete(history, system="demo", tools=tools)
    for message in client.chat.completions.captured["messages"]:
        print(message)
    print("stop_reason:", response.stop_reason)
    print("tool_calls:", [(call.name, call.input) for call in response.tool_calls])


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: 运行示例**

Run: `.\.venv\Scripts\python.exe -m examples.openai_protocol`
Expected: 依次打印 system / user / assistant(tool_calls) / tool 四条消息，最后 `stop_reason: tool_use` 与含 `read_file` 的工具调用。

- [ ] **Step 4: 创建 `docs/mechanisms/llm_protocol.md`**

内容包含：两条协议路径（`llm/anthropic.py`、`llm/openai.py`）、注册表选择方式、翻译规则表（引用 spec 第 4 节）、`reasoning_content` 回传要求与 400 风险、已知限制（无流式、无多模态、`max_tokens` 兼容垫片）、运行方式（`python -m examples.openai_protocol`）。

- [ ] **Step 5: 更新 `README.md` 与 `docs/architecture.md`**

README「配置真实模型」一节补充：

- `MODEL_PROTOCOL` 说明与两种协议的 `.env` 示例；
- 变量优先级（`LLM_*` > 协议对应旧名 > 另一套旧名）；
- 上表新增 `MODEL_PROTOCOL`、`LLM_KEEP_REASONING` 两行。

`docs/architecture.md` 的 `llm/` 说明补一行：`translate.py` 负责协议翻译，`providers.py` 是静态注册表。

- [ ] **Step 6: 运行示例回归测试**

Run: `.\.venv\Scripts\python.exe -m pytest tests/integration/test_examples.py -q`
Expected: 全部 PASS（新示例被自动纳入参数化）。

- [ ] **Step 7: 提交**

```bash
git add .env.example README.md docs/architecture.md docs/mechanisms/llm_protocol.md examples/openai_protocol.py
git commit -m "docs: document protocol selection and add offline OpenAI example"
```

---

## Task 9：全量验证

**Files:** 无代码改动。

- [ ] **Step 1: 全量测试**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: 全部 PASS，无 failure/error。

- [ ] **Step 2: 语法编译检查**

Run: `.\.venv\Scripts\python.exe -m compileall -q src`
Expected: 无输出、退出码 0。

- [ ] **Step 3: 离线演示仍可用**

Run: `.\.venv\Scripts\python.exe -m python_agent --demo`
Expected: `OFFLINE DEMO: status=completed`。

- [ ] **Step 4: 默认协议行为不变**

Run（在临时目录，确认不设 `MODEL_PROTOCOL` 时仍报凭据错误而非协议错误）：
`.\.venv\Scripts\python.exe -m python_agent hello`
Expected: 退出码 2，提示含 `LLM_MODEL` 与 `MODEL_ID`。

- [ ] **Step 5: 架构约束测试**

Run: `.\.venv\Scripts\python.exe -m pytest tests/core/test_architecture.py -q`
Expected: PASS（无 `exec`/`eval`/`globals`，无 `spec_from_file_location`）。

---

## Task 10（需授权）：真实 DeepSeek OpenAI 端点联调

**Files:** 无代码改动。

- [ ] **Step 1: 向用户确认授权与密钥来源**

真实 API 调用会产生费用，且项目约定要求显式授权。让用户在 `.env` 中填好 `LLM_API_KEY`，不要让我读取或打印真实密钥内容。

- [ ] **Step 2: 运行一次带工具的任务**

```powershell
$env:MODEL_PROTOCOL="openai"
$env:LLM_BASE_URL="https://api.deepseek.com"
$env:LLM_MODEL="deepseek-flash"
.\.venv\Scripts\python.exe -m python_agent --no-memory --max-turns 6 "读取 README.md 的前 10 行并告诉我项目是什么"
```

Expected: 退出码 0，输出包含对 README 的概括；过程中至少一次 `read_file` 工具调用。

- [ ] **Step 3: 验证第二轮请求带回 reasoning_content**

在同一次运行中确认没有 400 错误；若出现 400 且信息与 `reasoning_content` 相关，检查 `keep_reasoning` 是否被设为 false。

- [ ] **Step 4: 记录结果**

把实际命令、退出码与关键输出写入 `docs/verification.md` 或本次会话结论中。

---

## 自检结论

- **Spec 覆盖**：第 3 节→Task 1；第 4 节→Task 2/3；第 5 节→Task 4；第 6 节→Task 5；第 7 节→Task 6；第 8 节→Task 2/3/4/6/7；第 9 节→Task 8；第 12 节→Task 9/10。
- **测试文案兼容**：`ConfigError` 新文案同时包含 `LLM_MODEL` 与 `MODEL_ID`，因此 `test_cli.py:24` 与 `test_runtime.py:34` 无需改动。
- **类型一致**：`Provider.create_model(client, settings)`、`OpenAIModel(client, model_name, keep_reasoning)`、`to_openai_messages(messages, *, system, keep_reasoning)`、`from_openai_response(response, *, keep_reasoning)` 在各 Task 间一致。
