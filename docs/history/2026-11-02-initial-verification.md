# 初版验收记录

日期：2026-11-02。项目：`D:\codex-pj\python_agent\python_agent`。

## 环境

- Windows / PowerShell 7。
- 项目独立 `.venv`，Python 3.13.9；未在全局 Python 安装依赖。
- 依赖解析记录在 `uv.lock`；本次 SDK 为 anthropic 2.3.0。
- 所有模型响应使用测试替身或离线 MockAgentRunner；没有调用真实模型 API。

## 已执行结果

| 检查 | 结果 |
| --- | --- |
| `.venv\Scripts\python.exe -m pytest -q` | **49 passed**，最终源码运行 4.70 秒 |
| `.venv\Scripts\python.exe -m compileall -q src` | 通过 |
| `uv build --wheel --out-dir .venv\verification\wheels` | 成功构建 `python_agent-0.1.0-py3-none-any.whl` |
| 在第二个隔离环境离线安装 wheel | 通过；不使用 editable（可编辑安装） |
| 从项目外临时目录导入 wheel | 实际导入路径位于第二环境的 `site-packages` |
| wheel 的 `python -m python_agent --help` | 无凭据可运行，退出码 0 |
| wheel 的 `python -m python_agent --demo` | `status=completed agents=11 tokens=883`；token 数为模拟值 |
| wheel 的 `python -m python_agent --resume` | `status=completed agents=0 tokens=0` |
| 在项目外运行 wheel 对应的全部测试 | **49 passed**，9.24 秒 |
| 原课程仓库 `git status --short` | 空；HEAD 保持 `ce8f9f186058939da54c9d6fead78dfb5d0fd6c3` |

构建产物与独立安装验证环境位于 `.venv/verification/`，不作为源码提交内容。临时演示工作区由测试自动创建和清理，项目根目录没有生成真实 `.env`。

## 测试覆盖

- 配置文件不覆盖进程变量、不修改环境、隐藏凭据 repr、缺失配置和非法限制。
- 真实 SDK 仅构造客户端的离线测试：API key、token 及两者同时配置时只选择一种显式认证，避免读取其他凭据。
- 文件工具调用与结果配对、越界拒绝、PowerShell 中文输出和退出码。
- 任务依赖、循环检测、认领/完成、可重入任务锁。
- 跨进程工作流锁、合法名称、稳定缓存恢复、恢复参数一致性。
- 工作流使用宿主客户端、动态模拟 MCP 工具池更新。
- Goal 的继续、完成、失败、异常、清除/替换、轮数与连续阻止上限。
- 后台任务等待、完成证据回注、通知仅消费一次、审批先于后台派发。
- 队友事件回注、退出时停止 idle 队友并释放未完成任务认领。
- 内置与工作区技能加载、记忆存储边界、回合结束提取记忆、一次性 cron 投递。
- 无凭据 CLI、离线演示和恢复、无历史恢复错误提示。

## 已修复的验收发现

真实 SDK 构造测试发现，当前 SDK 不允许同时传入 `api_key` 与 `auth_token`，即使另一个为空字符串也不允许。已先用三组回归用例复现失败，再将初始化改为仅传一个认证参数；最终源码和 wheel 两套环境全部通过。

## 未验证和能力边界

- 未验证真实 Anthropic 或第三方服务的鉴权、模型权限、网络、配额、工具调用兼容性和费用。
- 未连接真实 MCP 服务；课程 MCP 返回模拟数据。
- 未在 Linux/macOS 运行；POSIX 文件锁保留对应实现，本次仅验证 Windows。
- 未对真实用户 Git 仓库执行 worktree 创建或移除；未做生产规模并发及长时间常驻验收。
- 普通聊天、Goal 和队友上下文没有整体会话恢复功能；权限层不是操作系统沙箱。
- 未创建 Git 仓库、commit、push 或 PR。
