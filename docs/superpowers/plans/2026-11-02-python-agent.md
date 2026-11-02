# Python Agent Implementation Plan

> **For agentic workers:** 使用 executing-plans 的逐项执行方式在当前会话实施；不创建子 Agent、不执行 commit。步骤使用复选框记录进度。

**Goal:** 将本地课程整合为独立、可安装、可离线验证的初版 Agent。

**Architecture:** 保留上游核心机制，使用独立配置与会话适配层连接 Memory、Workflow 和 Goal。统一 CLI，不再从课程相邻目录动态加载代码。

**Tech Stack:** Python、anthropic、python-dotenv、PyYAML、pytest、Windows/PowerShell。

## Task 1: 独立工程和来源

- [x] 创建 `pyproject.toml`、`src/python_agent/`、`.env.example`、`.gitignore`、`LICENSE`、`NOTICE.md`。
- [x] 用 `uv venv .venv --python D:\anaconda\python.exe` 创建隔离环境；用 `uv pip install --python .venv\Scripts\python.exe -e ".[dev]"` 安装项目。
- [x] 将 s15、s09、s16、s17 的运行时复制到项目内部，使用项目包内独立命名空间替换相邻课程加载；保留原仓库不变。

## Task 2: 初始化与平台适配

- [x] `config.py` 从显式 `.env` 和环境变量读取配置，`bootstrap.py` 注入客户端与工作目录；模块导入无密钥可用。
- [x] `locking.py` 在 Windows/POSIX 提供同一锁接口，替换 task store 和 workflow 锁；Windows 命令使用 `pwsh`。
- [x] 验证缺失配置、路径穿越、任务依赖、互斥锁；对应测试全部通过。

## Task 3: 统一会话和 CLI

- [x] 在核心循环停止点接入 GoalController，增加轮数上限、token 统计与后台等待。
- [x] `session.py` 管理命令、会话与事件，`cli.py` 提供交互、单次 prompt、`--workspace`、`--env-file`、`--demo` 和 `--resume`。
- [x] 用模拟客户端验证工具调用结果配对、Workflow 动态注册、Goal 停止决策、后台通知、错误和轮数限制；对应测试全部通过。

## Task 4: 文档与完整验收

- [x] 编写中文 `README.md`、`AGENTS.md`、`docs/capabilities.md`，记录结构、安装、配置、启动、演示、限制和数据位置。
- [x] 运行 `python -m pytest -q`、`python -m compileall -q src`、`python -m python_agent --help` 和离线 workflow demo/resume。
- [x] 更新设计与计划验收状态，核对源仓库 Git 状态不变，交付结果与未验证范围。

## 最终验收

源码环境与独立 wheel 安装环境均为 **49 passed**；编译、构建、离线演示和缓存恢复通过。另补充真实 SDK 无请求构造回归，修复互斥认证参数问题。详情见 `docs/verification.md`。本次未执行 Git 提交，未调用真实模型 API。
