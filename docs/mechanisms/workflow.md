# Workflow：可信编排、并发与可恢复执行

## 目的与入口

workflow（工作流）把稳定的任务步骤写成可信 Python 编排，让模型通过一个工具启动。模型提供名称和 JSON 参数，注册表决定可运行的代码。

```python
from python_agent.mechanisms.workflow import WorkflowRuntime, MockAgentRunner

runtime = WorkflowRuntime(workspace / ".runtime", runner_factory=MockAgentRunner)
out = await runtime.run_workflow("review-changes", {"changes": "..."})
same = await runtime.run_workflow("review-changes", resume_from_run_id=out["launched"]["runId"])
tools = runtime.tools()
```

构造 `WorkflowRuntime(store, runner_factory=None)` 默认注册 `review-changes`。缺少 runner（步骤执行器）配置时任务会以 `failed` 和明确 `result.error` 结束，绝不自动切换为 mock（模拟）。正式执行可传 `runner_factory=lambda: ModelAgentRunner(model)`；它只依赖 `ModelClient`，不会自行创建客户端。

## 文件与数据流

| 文件 | 职责 |
| --- | --- |
| `models.py` | 运行结果、任务状态、预算、名称和 runId 校验 |
| `registry.py` | 实例拥有的可信函数注册表与元数据校验 |
| `runner.py` | `ModelAgentRunner` 和显式 `MockAgentRunner` |
| `primitives.py` | `agent/parallel/pipeline/workflow/phase/log` |
| `journal.py` | 追加日志、稳定调用键与缓存 |
| `runtime.py` | runId 分配、锁、快照、生命周期、同步桥接 |
| `schema.py` | 精简 JSON Schema（JSON 结构约束）验证 |
| `tools.py` | 绑定该 runtime 实例的 `Tool` |
| `samples.py` | 正式审查样例：按维度审查，再逐项验证 |

`register(meta, script_fn)` 接受包含 `name/description` 和可选 `phases` 的元数据。脚本签名是 `async script_fn(ctx, args)`。注册时复制元数据，各实例的注册表、模型工厂、锁和存储目录相互独立。

启动路径：名称和参数校验 → 排他创建快照占位文件，生成 `wf_<name>_<16位十六进制>` → 获取整次运行的线程锁和跨进程文件锁 → 写启动快照 → 构造 `ExecutionState` → 执行注册脚本 → 关闭 journal（追加日志）→ 保存结果与终态快照并更新 `last_run.txt`。

返回值沿用原结构：`{"launched": {...}, "result": ..., "task": {...}}`。`task` 含状态、`usage.agents/tokens` 和进度事件。脚本或 runner 异常记录为失败结果；未知名称、非法参数或损坏恢复文件直接抛出 `WorkflowInputError`。

同步工具调度调用 `run_workflow_sync(**args)`，结果为 JSON 字符串，输入错误转为 `Error: ...`。已处于异步事件循环时应直接 `await run_workflow()`。`tools()` 返回的 `Workflow` 工具绑定当前实例，不修改外部模块函数。

## 编排与恢复

- `ctx.agent(prompt, schema=None, label=None)` 调用一个步骤。带 schema 时验证输出，失败重试一次；重试也受并发限制。恢复缓存同样重新验证结构。
- `ctx.parallel(thunks)` 等待所有步骤；某一步失败时，先等待其余步骤结束再关闭 journal，避免结果写入已经关闭的文件。
- `ctx.pipeline(items, *stages)` 每项按阶段串行，多项并发，阶段参数为 `(previous, original, index)`。
- `ctx.workflow(name, args=None)` 最多内嵌一层，子工作流共享 journal、预算、信号量和调用计数。
- `phase()` 去重上报阶段，`log()` 追加进度日志。

每次成功步骤追加 `{key, value}` 到 `<runId>.journal.jsonl` 并 flush（刷新缓冲）。键依据种类、标签、提示词和排序后的 schema 计算 SHA-256，沿用旧版稳定键格式，不依赖并发完成顺序或 Python 进程随机 hash。

恢复必须使用同一工作流名称和原参数；省略参数时读取快照。已完成步骤命中缓存，不再调用模型；部分失败后的新实例也可恢复。损坏的快照或 journal 会被拒绝，不截断原日志。`read_last_run()` 返回最近结束运行的 ID，`workflow_run_lock(run_id)` 可直接用于互斥验证。

## Python 知识与边界

`asyncio.Semaphore(8)` 限制同时运行的模型步骤，单次运行最多 1,000 次 `agent()` 调用。`asyncio.to_thread()` 兼容同步模型接口；并发结束后由事件循环串行更新共享预算和日志。预算来自 `args.budget`，按模型返回的实际 token 数结算，因此它是运行时限制，无法在外部调用发生前精确保证消费量。

`contextmanager`（上下文管理器）保证异常时释放锁；平台差异封装在 `infrastructure.locking` 中。运行数据通过实例目录保存，所有运行身份都校验格式与路径边界。快照用临时文件加 `os.replace()` 替换；日志不承诺断电事务，截断的 JSON 行会拒绝恢复。

注册表只接受宿主传入的可信函数，模型不能指定 Python 路径、导入脚本或提交源代码。精简 schema 仅处理 object/array/string/boolean/number/integer、required 与 enum，不是完整 JSON Schema 实现。`review-changes` 只分析传入文本，步骤没有文件与 Shell 工具。

在项目根目录执行，示例在临时目录运行正式 runtime，并恢复相同 runId：

```powershell
.\.venv\Scripts\python.exe -m examples.workflow
.\.venv\Scripts\python.exe -m pytest -q tests/mechanisms/test_workflow.py
```

实现改编自 MIT 许可的 `learn-claude-code/s16_workflow_runtime`；来源见 `LICENSE` 与 `NOTICE.md`。
