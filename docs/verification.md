# 0.2.0 机制拆分验收记录

日期：2026-11-02。项目：`D:\codex-pj\python_agent\python_agent`。

初版记录另存于 [历史验收](history/2026-11-02-initial-verification.md)。当前源码按 [架构说明](architecture.md) 拆分，学习入口见 [学习路线](learning-guide.md)。

## 环境与范围

- Windows、PowerShell 7、项目独立 `.venv`、Python 3.13.9。
- `uv.lock` 固定依赖，anthropic 2.3.0；包版本更新为 0.2.0。
- 模型任务使用 FakeModel/FakeClient/MockAgentRunner；真实 SDK 仅测试客户端构造，不发模型请求。
- 真实 Shell 测试只执行临时工作区命令；Git worktree 验证和示例仅使用自行创建的临时仓库与合成提交。
- 未读取真实 `.env` 值、未调用真实模型 API、未连接真实 MCP、未提交或推送项目代码。

## 已执行结果

| 检查 | 结果 |
| --- | --- |
| 源码环境 `python -m pytest -q` | **150 passed in 16.29s** |
| `python -m compileall -q src examples` | 通过 |
| 原行为回归迁移 | 初版 49 项测试的对应行为保留，改用公开组件接口 |
| 全部学习示例 | 19 个均通过；子进程禁止外部 socket 连接，仅允许 Windows asyncio 内部 socketpair |
| 源码结构 | 78 个运行 Python 文件（含包入口，不含内置技能参考代码）；最大文件 211 行 |
| 中文机制材料 | 18 篇机制说明、学习路线、架构、示例索引齐全；30 份 Markdown 的本地链接检查通过 |
| `uv build --wheel` | 成功构建 `python_agent-0.2.0-py3-none-any.whl` |
| wheel 内容 | 包含新的机制目录与 4 个内置技能；不含旧 `python_agent/runtime/` |
| 第二隔离环境安装 wheel | 成功；实际导入路径为第二环境 `site-packages`，版本 0.2.0 |
| 项目外临时目录：wheel CLI help/demo/resume | 全部退出 0；demo completed；resume agents=0、tokens=0 |
| 第二环境全部测试 | **150 passed in 16.43s** |
| 原课程仓库 | `git status --short` 空；HEAD 仍为 `ce8f9f186058939da54c9d6fead78dfb5d0fd6c3` |

独立安装验证中，测试与示例文件由本地 checkout 提供，运行包来自 wheel；结构测试检查源码目录，行为测试使用已安装包。不是把测试、docs 或 examples 宣称为 wheel 自带资源。

离线演示首次显示 `status=completed agents=11 tokens=883`，数值来自模拟 runner；恢复显示 `agents=0 tokens=0`。未产生真实 API 费用。

## 一键启动验证

`start.cmd` 与 `start.ps1` 未改写，实际复验：

- 从项目外目录运行 `start.cmd --help`：退出 0。
- `start.cmd --demo --workspace <含中文和空格的临时路径>`：completed，退出 0。
- `start.ps1 --resume --workspace <同一路径>`：缓存命中，退出 0。
- 显式指定不存在的配置文件，清除模型环境变量后启动：退出 2，保留配置提示；未发送模型请求。
- 将 PowerShell 脚本复制到缺少 `.venv` 的临时目录：退出 2，给出 README 环境指引。

本次未改写启动脚本；验收时的 SHA256：

```text
start.cmd  B67CE7E969E19E7EA015F98E4F2EE9AE390F51A6B25FBBF3C194C5ADF9BF4652
start.ps1  8FDB636E4DFA6575F38B4D49290683CA77AAE2B7D32C592B84D7B42F1AEBDE12
```

## 交叉审查与回归修复

独立审查分别核对机制拆分与代码质量，并与旧逻辑比较。最终定向复核 18 项通过，无剩余重要发现。

此次补充回归覆盖：

- 模拟 MCP 只读路由不能被模型额外参数改成写入路由；固定路由使用工厂闭包。
- 非截断工具轮恢复默认 max_tokens 预算。
- 历史压缩不导致本轮最终回答丢失。
- 停止前不确认尚未处理的持久一次性调度；失败时恢复交付。
- 调度指令保留在当前会话的有效请求中，跨回合 `/compact` 仍是权威输入。
- 持续截断和其他终止出口释放已完成任务的工作目录租约。
- 主/子 Agent 停止后不执行同响应后续工具；取消结果仍与 tool_use_id 配对，最后一轮返回 stopped。
- 审批后、Stop hook 后及 Goal 后检查停止，避免停止后开始新工具或辅助模型调用。

## 保留与未验证边界

任务、记忆、邮箱、定时和工作流的文件格式及稳定缓存键不变，无数据库迁移。旧源码与测试备份在本机 `.venv/refactor-baseline/`，已迁出的旧构建目录和缓存也归档在该处；不参与运行或发布。

未验证真实模型鉴权/模型权限/第三方协议兼容性和费用；MCP 仍仅模拟。未在 Linux/macOS 运行，未做断电恢复或生产负载验收。文件路径/权限层不是操作系统沙箱，普通聊天、队友和 Goal 不提供完整会话恢复；已开始的同步网络调用仍依赖 SDK 超时退出。
