# 普通会话续接与聊天历史实施计划

> **实施方式** 按任务使用 `subagent-driven-development` 或 `executing-plans` 执行并维护任务清单。Git 提交遵循项目的单独授权约定。

**Goal** 从统一的 `--sessions` 入口新建、命名、查阅并恢复多段普通会话。

**Architecture** 会话存储只处理已提交对话。短时间的提交锁协调元数据和快照，一段会话另有贯穿交互生命周期的写租约。CLI 先处理本地操作，再为交互分支加载模型配置和会话快照。

**Tech Stack** Python 3.11+、JSON/JSONL、已有跨平台文件锁、pytest。

[首版设计](../specs/2026-12-04-session-resume-workspace-extensions-design.md) · [依赖计划](2026-12-04-agent-home.md)

## 任务 1 · 会话快照、原文历史和跨进程写入锁

**文件** `src/python_agent/mechanisms/conversations.py`（新增）、`tests/mechanisms/test_conversations.py`（新增）。

- [x] 编写保存后通过新实例读取的用例。再用 `monkeypatch` 包装 `publish_meta`，在写完快照和历史后抛出 `OSError`。重启仍看到上次成功的轮次。清除故障再写一次，预期被中断的原文不进入已提交历史。另写子进程竞争同会话及两会话可并行的用例。写租约使用 `file_lock(blocking=False)`。

```python
def test_checkpoint_can_be_read_by_a_new_store(tmp_path):
    from python_agent.infrastructure.agent_home import AgentHome
    from python_agent.mechanisms.conversations import ConversationStore, ModelIdentity

    workspace = tmp_path / "repo"
    workspace.mkdir()
    home = AgentHome(tmp_path / "home")
    entry = home.register(workspace)
    store = ConversationStore(home)
    identity = ModelIdentity("anthropic", "https://example.test", "mock-model")
    created = store.create(entry.id, "日报", identity)
    with store.writer(entry.id, created.id) as writer:
        writer.save_turn(
            turn_id="e" * 32, question="今天做什么？", answer="先跑测试。",
            messages=[{"role": "user", "content": "今天做什么？"}],
        )
    reopened = ConversationStore(home)
    assert [turn["question"] for turn in reopened.history(entry.id, created.id)] == ["今天做什么？"]
    assert reopened.resume(entry.id, created.id).messages[0]["content"] == "今天做什么？"
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_conversations.py -q`，预期先因缺少存储接口失败。
- [x] 实现 `ConversationStore(home)`，含 `create(workspace_id, name, identity)`、`sessions(workspace_id)`、`locate(session_id)`、`rename(workspace_id, session_id, name)`、`latest(workspace_id)`、`writer(workspace_id, session_id)`、`resume(workspace_id, session_id)` 与 `history(workspace_id, session_id)`。名称可重复，限制为非空可显示文本，空名使用缺省显示。提交时间存 UTC，用会话 ID 作为稳定的并列排序条件。空会话可显示在列表，只有提交过完整轮次的会话可被 latest 选中。
- [x] 使用 `meta.json` 作为提交点，包含 `last_turn_id`、`updated_at`、`history_bytes` 和 `identity`。历史每行保存 `turn_id`、`time`、`question`、`answer`；快照保留 `turn_id` 和 `messages`。写入前从 meta 找到当前或上一个快照中的已提交版本。另设短锁 `commit.lock`，使历史、上下文和改名都以同一份已提交元数据为依据。锁内先保存已有快照到 `context.previous.json`，再发布新快照，然后在历史文件中截断未提交尾部并追加新行，最后原子替换 meta。任一步失败时读取以旧 meta 为准。写租约 `writer.lock` 只由交互会话持有，列表和历史不会占用写租约。

```python
def save_turn(self, *, turn_id, question, answer, messages):
    with file_lock(self.paths.commit_lock):
        old = self.read_meta()
        previous = self.read_matching_context(old.last_turn_id)
        if previous is not None:
            atomic_json(self.paths.previous_context, previous)
        atomic_json(self.paths.context, {"turn_id": turn_id, "messages": messages})
        now = datetime.now(timezone.utc).isoformat()
        history_end = self.append_history_at(old.history_bytes, {
            "turn_id": turn_id, "time": now, "question": question, "answer": answer,
        })
        self.publish_meta(replace(old, last_turn_id=turn_id, history_bytes=history_end, updated_at=now))
```

`read_matching_context` 依次按 meta 中的 ID 从当前和上一个快照选取匹配内容。首次提交前空会话返回空消息。历史按二进制字节数读取且逐行校验。`append_history_at` 在追加前核对文件长度至少达到已提交字节数，截断超出的未提交尾部，追加以换行结尾的 UTF-8 JSON 后刷新文件。共享 `atomic_json` 沿用集中存储计划的同目录写入和原子替换。公开读取路径在创建短锁前核对会话存在。

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/mechanisms/test_conversations.py -q`。预期中断及故障后仍能读取上一轮，第二个进程会收到占用提示。

## 任务 2 · 在普通轮次结束时记录上下文和最终原文

**文件** `src/python_agent/core/models.py`、`src/python_agent/core/loop.py`、`src/python_agent/core/session.py`、`src/python_agent/session.py`、`tests/integration/test_managed_session.py`（新增）、`tests/integration/test_session.py`、`tests/core/test_recovery_boundaries.py`。

- [x] 使用现有 FakeClient 写入一次工具调用和最终回复。新开会话后断言调用及结果仍配对，工具不重放，逐轮历史只写原始用户输入和最终答复。再覆盖压缩后读到早期原文、`KeyboardInterrupt`、`limit`、只有工具、保存失败和异步通知。用 `monkeypatch` 让打开后的 executor 遇到历史调用即失败，下一轮的真实任务由模拟模型得到验证。

```python
assert result.final_text == "最终结论"
assert [row["answer"] for row in conversations.history(workspace_id, session_id)] == ["最终结论"]
assert capped.status == "limit"
assert len(conversations.history(workspace_id, session_id)) == 1
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_managed_session.py tests/integration/test_session.py -q`。预期新用例先因入口未绑定写租约、历史未保存或缺少 `final_text` 失败。
- [x] 向 `TurnResult` 增加可选 `final_text` 字段，只在模型产生最终回复且整个普通轮次返回时设置。保留 `text` 与 `display_text` 现有终端语义，模型工具调用过程的可见提示继续由 trace 展示。`core/session.py` 在追加用户消息前捕获用户原文，托管会话选择在 `kind == "user"` 的完整结果处保存。使用 `_run_turn` 已有的 turn ID，保持现有追踪和用量关联。

```python
if managed_writer is not None and kind == "user" and result.final_text is not None:
    try:
        managed_writer.save_turn(
            turn_id=turn_id, question=original_query,
            answer=result.final_text, messages=self.state.messages,
        )
    except OSError:
        self.components.console.print("会话保存失败。下次可从上一个完整轮次恢复。")
```

- [x] 打开保存会话时用提交快照填充新的 `SessionState.messages`，重新按启动配置创建运行组件和权限。保留工具调用、结果配对及模型协议所需的内部内容块。后台进程、Goal、授权和 MCP 连接随新会话初始化；普通未托管启动不写聊天正文。中断后的下一次续接只取已提交轮次。现有 `.usage` 的进程级会话 ID 维持含义，并继续通过轮次 ID 关联。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_managed_session.py tests/integration/test_session.py tests/core/test_recovery_boundaries.py -q`，预期全部通过。

## 任务 3 · 接入已确认 CLI 命令

**文件** `src/python_agent/cli.py`、`src/python_agent/session_cli.py`（新增）、`tests/integration/test_session_cli.py`（新增）、`tests/integration/test_cli.py`。

- [x] 用真实 `main([...])` 入口逐项测试 `list`、`new`、`continue`、`open`、`history`、`rename-session`、`rename-workspace`。全局列表覆盖两个带会话工作区和一个零会话工作区。显式筛选和归属冲突使用不同目录。工作区目录缺失时仍能列元数据和离线查历史。使用 FakeClient 注入交互路径并检查 `--resume` 离线演示仍通过。

```python
assert main(["--agent-home", str(home), "--sessions", "list"]) == 0
output = capsys.readouterr().out
assert "实验" in output and "课程" in output and "0 个会话" in output
assert main(["--agent-home", str(home), "--sessions", "list", "--workspace", str(course)]) == 0
assert "实验" not in capsys.readouterr().out
```

- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_session_cli.py -q`，预期 CLI 尚无 `--sessions` 支持或子操作失败。
- [x] 将 `--sessions` 设为现有互斥组内需提供子操作的参数，按参数数量验证并使用子命令模块分流。明确的 `--workspace` 筛选列表，默认列所有。`new` 和 `continue` 使用当前工作区或显式目标。`open`、`history`、`rename-session` 使用稳定 ID，显式工作区与会话归属冲突时报错；已确认的工作区不存在仍允许读历史和元数据。`rename-workspace` 使用工作区 ID。`list`、`history`、改名在模型配置前返回。所有本地格式错误返回可行动提示，用户请求字段及内部配置不写入错误日志。

```python
if action == "list":
    entries = home.entries()
    if explicit_workspace is not None:
        selected = home.lookup(explicit_workspace)
        entries = [selected] if selected is not None else []
    show_workspaces(entries, store)
    return 0
```

- [x] 交互分支在创建真实模型或开始会话事件前，比较保存的 `ModelIdentity(protocol, service, model)`，依据该协议实际服务地址构造非敏感服务标识。比较时使用实际生效服务地址的哈希。非空 URL 查询参与计算，元数据只保存指纹。凭据、URL 用户信息和片段不参与该比较。对配置不匹配、会话占用和项目目录不可用给出明确错误。让已有普通 CLI 和 `--resume` 的分支按原行为运行。
- [x] 运行 `.\.venv\Scripts\python.exe -m pytest tests/integration/test_session_cli.py tests/integration/test_cli.py tests/integration/test_managed_session.py -q`。预期全部通过，普通单次任务和离线演示仍可使用。
