# 模型清单扩充与按服务商选择实施计划

> **执行说明**　按下列任务顺序执行并更新检查项。可使用 `executing-plans` 或 `subagent-driven-development`。先完成离线验证，再按计划迁移本机清单。真实 API 请求和 Git 提交分别沿用项目授权规则。

**目标**　为 OpenAI 和 MiMo 提供共享连接配置，在 `/model` 中按服务商展示并用编号选择。兼容现有清单、快捷命令及会话续接。将本机 OpenAI 组选成已确认的四个模型并移出 Luna。

**架构**　清单解析层把共享写法和旧式完整条目规范化为现有 `ModelProfile` 与 `ModelConnection`。终端菜单消费当前读取结果，编号和快捷命令共用原有预览、确认与会话交接逻辑。

**技术栈**　Python 3.11+、现有 `tomllib` 和 `python-dotenv`、pytest、PowerShell 7。

依据 [已确认设计 Q1–Q6](../specs/2026-12-06-grouped-model-catalog-design.md) · [讨论记录](../../discussions/2026-12-06-grouped-model-catalog.md) · [开发环境](../../environment/README.md)

---

## 开工检查和文件职责

- [x] 在仓库根运行 `git status --short --branch`，记录现有改动并沿用当前工作区。运行 `.\.venv\Scripts\python.exe -m pytest -q`，记录本轮实际基线。上一次交付基线见 [0018 模型切换](../../progress/0018-model-switching.md)。

| 文件 | 本轮职责 |
| --- | --- |
| `src/python_agent/model_profiles.py` | 解析共享连接，统一校验新旧条目，返回有效模型及脱敏的局部问题。 |
| `src/python_agent/model_cli.py`、`src/python_agent/commands.py` | 分组、编号、输入取消及帮助文案。两个选择入口共用已有切换流程。 |
| `src/python_agent/session_cli.py` | 从有效清单匹配历史模型身份，给出可操作的无匹配或配置错误。 |
| `tests/test_model_profiles.py`、`tests/integration/test_model_profiles_cli.py`、`tests/integration/test_model_switching.py`、`tests/integration/test_session_cli.py` | 覆盖清单解析、启动、选择和续接，使用临时目录及模拟客户端。 |
| `docs/mechanisms/model_switching.md`、`examples/model_switching.py` | 给出共享写法、迁移说明与离线运行示例。 |

## 任务 1 · 规范化共享连接与旧条目

**文件**　修改 `src/python_agent/model_profiles.py`、`tests/test_model_profiles.py`。

- [x] 先加一条并存回归，验证共享 OpenAI 模型和旧式完整 MiMo 条目解析成功。同一个共享表下的第二个模型沿用同一连接。文件内保留原有凭据隔离测试。

```python
def test_shared_openai_and_inline_mimo_can_coexist(home, tmp_path, monkeypatch):
    write_catalog(home, '''
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "OPENAI_API_KEY" }

[models.openai-sol-62]
provider = "openai"
model = "gpt-6.2-sol"

[models.openai-astra-62]
provider = "openai"
model = "gpt-6.2-astra"
''' + MIMO_PROFILE)
    (home.root / "credentials.env").write_text("LLM_AUTH_TOKEN=offline-mimo\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai")
    view = load_model_catalog(home)
    assert set(view) == {"openai-sol-62", "openai-astra-62", "mimo"}
    sol = resolve_model_settings(home, "openai-sol-62", tmp_path)
    astra = resolve_model_settings(home, "openai-astra-62", tmp_path)
    mimo = resolve_model_settings(home, "mimo", tmp_path)
    assert (sol.model, astra.model) == ("gpt-6.2-sol", "gpt-6.2-astra")
    assert sol.proxy_url == astra.proxy_url == "http://127.0.0.1:7890"
    assert sol.api_key == astra.api_key == "offline-openai"
    assert mimo.auth_token == "offline-mimo" and mimo.proxy_url is None
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/test_model_profiles.py -k shared_openai_and_inline_mimo`，确认新增用例因共享连接尚未解析而失败。
- [x] 保留安全路径读取和 TOML 解析，把根文档的 `models` 与可选的 `providers` 交给同一个规范化入口。按以下规则确定一条模型的连接来源，再复用现有端点、协议、代理、模型 ID 和凭据引用校验。`fallback_model` 与 `evaluator_model` 仍取自模型条目。

```python
connection_fields = {"protocol", "base_url", "credential", "proxy_url"}
fields_present = connection_fields.intersection(record)
if fields_present:
    # 旧式完整条目按现行规则验证，所有连接字段来自自身。
    effective_record = record
else:
    # 已校验的共享连接只提供连接字段，模型自身提供 provider 和 model。
    effective_record = {**connections[record["provider"]], **record}
```

- [x] 在实现中检查模型类型、`provider` 值、共享表是否存在及是否为表，再使用上面的分支。旧条目要求 `protocol`、`base_url`、`credential`，OpenAI 还要求 `proxy_url`。只写部分连接字段时明确报告缺失项，完整旧条目可和同服务商的共享条目同时使用。共享表中出现模型专属字段时报告配置位置。共用 `_read_credential` 中的引用校验，将字段校验与读取实际凭据分开。共享 OpenAI 仍须通过官方 HTTPS 端点、Responses 和专属代理校验，MiMo 的端点、认证类型及代理限制沿用原规则。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/test_model_profiles.py tests/test_config.py`。预期新旧配置均通过，部分覆盖、未知服务商和 OpenAI 代理错误有明确且脱敏的诊断。

## 任务 2 · 正确隔离局部错误和续接匹配

**文件**　修改 `src/python_agent/model_profiles.py`、`src/python_agent/session_cli.py`、`tests/test_model_profiles.py`、`tests/integration/test_model_profiles_cli.py`、`tests/integration/test_session_cli.py`。

- [x] 增加失败用例。给共享 OpenAI 连接设置无效代理，保留一个有效 MiMo 和一个完整旧式 OpenAI 条目。预期只有引用该共享连接的条目进入问题列表。另测共享表缺失、旧条目部分覆盖、非表类型和 TOML 语法损坏。用桩函数断言读取菜单时没有打开凭据文件。
- [x] 定义 `inspect_model_catalog(home) -> CatalogView`。`CatalogView.profiles` 返回按 TOML 顺序保存的有效 `dict[str, ModelProfile]`，`CatalogView.issues` 返回 `CatalogIssue` 序列，各项包含可安全展示的简称、可识别的 `provider` 和定位到字段的消息。不可安全展示的简称使用通用提示。只有根文档无法读取、语法损坏或 `models` 主表缺失时抛出整个清单错误。解析单个条目时捕获相应 `ConfigError`，用于诊断的文本保留字段名，不回显代理认证、凭据值、文件内容或原始异常。
- [x] `load_model_catalog(home)` 保留返回有效 `dict` 的接口。`resolve_model_settings(home, alias, workspace, env_file)` 复用任务 1 的规范化入口，选中坏条目时返回其具体错误，选中好条目才读取凭据。旧默认启动和离线会话历史、用量、追踪查询沿用现有入口。`SessionTarget.model_alias` 继续按已保存的协议、规范化端点及模型 ID 匹配，原简称缺失、改名或有效配置的身份发生变化时应用既有唯一匹配和显式选择规则。原简称配置有错时给出具体原因。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/test_model_profiles.py tests/integration/test_model_profiles_cli.py tests/integration/test_session_cli.py tests/integration/test_session_trace.py`。预期有效条目启动和续接不受无关错误影响，错误或缺失配置在 SDK 创建前被发现，旧会话身份检查通过。

## 任务 3 · `/model` 分组、编号和快捷切换

**文件**　修改 `src/python_agent/model_cli.py`、`src/python_agent/commands.py`、`tests/integration/test_model_switching.py`。

- [x] 用当前 `switch_cli` 测试夹具补齐以下行为。`/model` 展示当前模型、`OpenAI` 和 `MiMo` 分组，组内按清单条目顺序展示。编号跨组连续，仅有效条目有编号。回车退出菜单，越界或非数字给出提示，保留当前会话。更新原来仅查看 `/model` 的测试输入，在菜单阶段增加一次回车。
- [x] 用本次已渲染的候选列表建立编号映射，将选中的 `ModelProfile` 传给既有切换流程。`/model use <简称>` 同样从清单解析目标，随后共用问答选择、记忆授权、目标预览、确认和会话交接。已选中的编号只用于取得当前快照中的简称，正式会话沿用模型身份核验。

```python
# 候选按实际渲染顺序保存，其中只包含有效条目。
selected = displayed_choices[int(answer) - 1]
alias = selected.alias
settings = load_settings(alias)
if model_identity(settings) != model_identity(selected):
    raise ConfigError("模型清单在选择期间已更新，请重新选择。")
```

- [x] 在解析编号前做格式及范围检查。在取得 `settings` 时保留现有服务商和专属代理检查。用户确认后、准备交接前复查所选简称与身份，共用已准备的设置，避免用同一编号切到后来占用该位置的模型。若选中已移出的 Luna 或变更身份，提示重新选择并保留原会话。菜单、编号选择和取消均保持本地操作。
- [x] 用模拟输入验证编号与快捷命令都进入同一个预览和交接，同一终端可从 OpenAI 切到 MiMo 再回来。测试在编号输入前重排清单、在预览确认时替换目标身份、配置有误仍能选另一个组，以及回车取消后没有创建新会话。更新 `/help` 中的模型命令描述。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_model_switching.py tests/integration/test_model_profiles_cli.py tests/integration/test_session_cli.py tests/core/test_session_handoff.py`。预期测试中只有普通聊天触发模拟模型调用，两种选法的历史带入与续接结果一致。

## 任务 4 · 离线验收与使用文档

**文件**　更新 `docs/mechanisms/model_switching.md`、`examples/model_switching.py`。实现通过后更新 `docs/verification.md`、`docs/progress/README.md` 及下一可用交付记录。

- [x] 在机制说明中列出共享写法、完整旧写法、混用规则、四个简称、代理和字段错误提示。让现有 `examples.model_switching` 在临时数据目录中展示跨组编号选择、问答预览和退出后续接，保留模拟客户端。
- [x] 使用下面的命令做全量离线回归。预期全量用例、源码编译、离线示例和补丁检查通过。测试断言四个 OpenAI 模型解析到同一连接，MiMo 解析到独立连接，原默认启动行为、旧清单和旧会话均兼容。这里完成代码检查点，再进入本机迁移。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src examples/model_switching.py
.\.venv\Scripts\python.exe -m examples.model_switching
git diff --check
```

## 任务 5 · 本机清单迁移与回退

**目标文件**　当前 Agent Home 的 `models.toml`，本机已核实为 `D:\.pyagent\models.toml`。迁移在任务 4 通过后执行。替换本机文件前按项目约定确认影响与回退方式。

- [x] 执行前重新核对 Agent Home、现有模型简称及 Luna 会话元数据，记录现有文件哈希。若期间新增 Luna 会话，告知移出配置后仍可离线查阅历史，恢复备份里的相同模型身份即可续接。只检查现有配置和凭据来源，不打印密钥或带认证信息的代理地址。
- [x] 在同一个 PowerShell 会话建立候选文件。候选位于同一磁盘，当前清单仍提供启动配置。

```powershell
$catalogPath = 'D:\.pyagent\models.toml'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmssfff'
$originalHash = (Get-FileHash -LiteralPath $catalogPath -Algorithm SHA256).Hash
$stageHome = Join-Path (Split-Path -Parent $catalogPath) "catalog-stage-$stamp"
$candidate = Join-Path $stageHome 'models.toml'
$backup = "$catalogPath.pre-grouping-$stamp.bak"
New-Item -ItemType Directory -Path $stageHome -ErrorAction Stop | Out-Null
Copy-Item -LiteralPath $catalogPath -Destination $candidate -ErrorAction Stop
notepad $candidate
```

- [x] 在候选里，把原 `openai-luna` 的 `protocol`、`base_url`、`proxy_url` 和完整 `credential` 引用放到 `[providers.openai]`，移出 `[models.openai-luna]`，加入四个新条目。未被此次迁移涉及的既有配置继续保留。示例使用已说明的本机代理和 `.env.openai` 引用，执行时以当时实际可用的原条目为准。相对凭据路径仍以正式 Agent Home 为基准。

```toml
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { file = 'D:\codex-pj\python_agent\python_agent\.env.openai', env = "OPENAI_API_KEY" }

[models.openai-sol-62]
provider = "openai"
model = "gpt-6.2-sol"

[models.openai-astra-62]
provider = "openai"
model = "gpt-6.2-astra"

[models.openai-terra-61]
provider = "openai"
model = "gpt-6.1-terra"

[models.openai-sol-61]
provider = "openai"
model = "gpt-6.1-sol"
```

- [x] 在候选中添加 `[providers.mimo]` 和对应模型条目。协议、端点、模型 ID 取自当前实际使用的 MiMo 连接。先核对启动器选用的 `--env-file` 和进程环境。同名进程变量覆盖文件，`LLM_*` 优先于当前协议的兼容变量。模型名可来自 `LLM_MODEL` 或 `MODEL_ID`。如果普通启动实际指向另一服务，使用用户选定的既有 MiMo 连接。凭据只引用变量名和存放位置。进程变量可写 `credential = { env = "LLM_API_KEY" }`，指定 dotenv 时加 `file`，Anthropic 兼容协议使用认证令牌时加 `kind = "auth_token"`。下例对应仓库示例的 MiMo 配置，执行时以实际来源为准。[配置优先级](../../../src/python_agent/config.py#L110)

```toml
[providers.mimo]
protocol = "anthropic"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { file = 'D:\codex-pj\python_agent\python_agent\.env', env = "LLM_API_KEY" }

[models.mimo-flash]
provider = "mimo"
model = "mimo-v2.6-flash"
```

- [x] 用实现后的公开清单检查接口验证候选。此检查校验结构和有效模型，不读取密钥或创建模型客户端。另用任务 4 的模拟示例验证菜单交互。正式工作区可能已有调度任务，检查候选时直接使用下面的离线入口。

```powershell
$checkCatalog = @'
from pathlib import Path
import sys
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.model_profiles import inspect_model_catalog

catalog = inspect_model_catalog(AgentHome(Path(sys.argv[1])))
if catalog.issues:
    for issue in catalog.issues:
        print(issue.message, file=sys.stderr)
    raise SystemExit(1)
expected = {
    "openai-sol-62": "gpt-6.2-sol",
    "openai-astra-62": "gpt-6.2-astra",
    "openai-terra-61": "gpt-6.1-terra",
    "openai-sol-61": "gpt-6.1-sol",
}
actual = {alias: profile.model for alias, profile in catalog.profiles.items()
          if profile.provider == "openai"}
assert actual == expected
assert "openai-luna" not in catalog.profiles
assert any(profile.provider == "mimo" for profile in catalog.profiles.values())
print("清单校验通过，OpenAI 四项、MiMo 已登记、Luna 已移出。")
'@
$checkCatalog | & .\.venv\Scripts\python.exe - $stageHome
if ($LASTEXITCODE -ne 0) { throw '候选清单校验失败，保留原清单。' }
```

- [x] 候选通过且实际替换已获确认后，复核当前原文件哈希。用同卷替换在同一步创建原文件备份，再对正式清单执行同一只读校验。保留备份路径并记录实际结果。若校验失败，用备份回退后重新核对原哈希。

```powershell
if ((Get-FileHash -LiteralPath $catalogPath -Algorithm SHA256).Hash -ne $originalHash) {
    throw '原清单在候选准备期间发生变更，请重新核对。'
}
[IO.File]::Replace($candidate, $catalogPath, $backup)
$checkCatalog | & .\.venv\Scripts\python.exe - (Split-Path -Parent $catalogPath)
if ($LASTEXITCODE -ne 0) { throw "替换后的校验失败，原清单备份在 $backup。" }
```

回退使用备份的副本，保留原始备份与本次替换出的文件供核对。

```powershell
$restoreCandidate = "$catalogPath.restore-$stamp.tmp"
Copy-Item -LiteralPath $backup -Destination $restoreCandidate -ErrorAction Stop
[IO.File]::Replace($restoreCandidate, $catalogPath, "$catalogPath.reverted-$stamp.bak")
if ((Get-FileHash -LiteralPath $catalogPath -Algorithm SHA256).Hash -ne $originalHash) {
    throw '回退后哈希与原清单不一致。'
}
```

## 线上验收

- [x] 经用户授权，在临时工作区对四项模型执行短问答，并各补验一次首次代理连接失败的模型。GPT-6.2 Sol、GPT-6.1 Terra、GPT-6.1 Sol 通过问答。GPT-6.2 Sol 完成一次 `read_file` 往返。协议、模型、失败类别和 token 记录见 [线上验收](../../verification.md#openai-专属代理线上验收2026-12-06)。
- GPT-6.2 Astra 的两次尝试均遇到代理连接错误。用户随后确认将它和 GPT-6.1 Sol 移出本机清单，Astra 的本机验收就此结束。

## 实施结果

- 开工全量运行收集 785 项。运行期间测试源码编辑改变了断言回溯中的行文本，导致 11 项脱敏用例误报。代码稳定后单独重跑 11 项均通过。
- 最终定向组合 95 项通过，全量离线回归 804 项通过，耗时 100.39 秒。源码编译、模拟示例和差异检查通过。
- 本机候选由原清单生成，经只读校验后原子替换。正式清单显示四个 OpenAI 模型和 `mimo-flash`，已移出 Luna。备份哈希与原文件一致。迁移路径和交付细节见 [0021 交付记录](../../progress/0021-grouped-model-catalog.md)。
