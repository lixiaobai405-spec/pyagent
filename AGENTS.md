# 项目协作约定

- 默认中文交流，项目是 Python CLI Agent，入口 `python -m python_agent`。
- 使用 `.venv\Scripts\python.exe`；依赖在 `pyproject.toml`，验收版本在 `uv.lock`。不使用全局 Python 运行项目或测试。
- 执行位置是本目录 `D:\codex-pj\python_agent\python_agent`。源码位于 `src/python_agent/`，测试位于 `tests/`。
- 机制源码来自 MIT 许可课程，修改需保留 `LICENSE` 和 `NOTICE.md` 来源信息。不要重新依赖相邻课程目录。
- 结构：`core/` 会话与循环，`llm/` 模型接口，`tools/` 基础工具，`mechanisms/` 机制，`infrastructure/` 底层能力；`bootstrap.py` 显式组装。使用普通导入和实例状态，禁止重新引入旧动态模块加载/模块全局状态注入。
- 变更核心工具循环时检查工具调用/结果配对、通知、Goal、压缩和权限。任务不能反向导入团队，用显式 guard/callback 协作。
- Windows Shell 使用 PowerShell 7；`bash` 是兼容上游的工具名称，不代表运行 Unix Bash。
- 文件锁统一使用 `infrastructure/locking.py`，不要无条件导入 `fcntl`。涉及并发持久化必须验证跨进程互斥。
- 不读取或打印真实 `.env` 内容；结构参考 `.env.example`。配置加载不得覆盖进程环境变量或自动向上搜索。
- 默认只运行模拟模型和离线测试；真实 API、外部 MCP、部署、Git commit/push 需用户明确授权。
- 常规验证：`.\.venv\Scripts\python.exe -m pytest -q` 与 `.\.venv\Scripts\python.exe -m compileall -q src`。
- 不把 `.venv`、真实配置和工作区运行数据提交到仓库。不覆盖相邻 `learn-claude-code` 的文件。
- 每个机制同步维护 `docs/mechanisms/<机制>.md`、`examples/<机制>.py` 与行为测试。示例从项目根 `python -m examples.<机制>` 运行，必须默认离线、使用临时数据目录、复用正式组件。
- 保留 `start.cmd` / `start.ps1` 一键启动方式。旧实现备份在 `.venv/refactor-baseline/`，不属于运行依赖或发布内容。
