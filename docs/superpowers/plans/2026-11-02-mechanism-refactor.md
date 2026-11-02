# Mechanism Refactor Implementation Plan

> **For agentic workers:** 使用 subagent-driven-development 与独立机制任务推进；各任务只修改约定文件，统一接口后由主执行者组装并审查。不执行 Git commit/push，不调用真实 API。

**Goal:** 按用户确认的目录方案，将初版完整拆分为可单独阅读、可独立测试的机制，并为每个机制增加中文说明和离线示例。

**Architecture:** 正常包导入，显式实例状态和依赖注入。core 定义消息/调用/结果，模型适配隔离 SDK，机制提供服务对象及工具，bootstrap 负责组装。删除旧动态加载路径，保留 CLI、启动脚本及持久化格式。

**Tech Stack:** Python 3.11+、现有 anthropic/python-dotenv/PyYAML、pytest、Windows PowerShell 7。

## Task 1: 基线与公共契约

- [x] 运行当前 `.venv\Scripts\python.exe -m pytest -q`，记录基线；只备份明确源码和测试到 `.venv/refactor-baseline/`。
- [x] 创建 `core/models.py` 的 ToolCall/ModelResponse/TurnResult、`llm/client.py` 的 ModelClient、`tools/base.py` 的 Tool。消息使用字典列表，组件不依赖旧 runtime。
- [x] 保持 `start.cmd`、`start.ps1` 和真实配置不变；运行文件 metadata 盘点，禁止读取真实 `.env`。

## Task 2: 独立机制迁移

- [x] 迁移 memory、goals、workflow：显式 store/client/registry；保留记忆格式、Goal 决策、工作流快照/journal/锁/稳定缓存键。
- [x] 迁移 tasks、teams、scheduler、worktrees：任务依赖/所有权/锁、工作目录绑定、消息和审批/关机协议、cron 一次性可靠投递。
- [x] 迁移基础工具、permissions/hooks/todos/skills/background/subagents、context、MCP；保留权限与工具结果配对，动态模拟工具注册。
- [x] 每组迁移运行对应机制测试；对照旧逻辑独立审查状态迁移、失败分支和退出清理。

## Task 3: 核心与入口

- [x] `llm/anthropic.py` 规范化 SDK 响应并显式选择认证；`llm/recovery.py` 保留重试与降级。
- [x] `core/loop.py` 保留工具循环、MAX_TURNS、max_tokens 恢复、Goal Gate 和通知顺序；`core/session.py` 管理历史与事件。
- [x] `bootstrap.py` 使用构造函数组装，`commands.py` 处理斜杠命令；更新 CLI，根 `session.py` 仅保留稳定导出。
- [x] 用行为测试替代旧 host 的内部属性断言；移除旧 runtime 文件，不保留动态模块注入或巨型兼容宿主。

## Task 4: 中文学习材料

- [x] 每个机制增加 docs/mechanisms 下的中文说明：目的、入口、数据流、Python 知识点、示例命令与边界。
- [x] 每个机制增加独立可运行的 examples 脚本；复用正式组件，默认使用临时工作区和模拟模型，不读真实凭据、不联网。
- [x] 更新 README、AGENTS、NOTICE、能力表、architecture、learning-guide，链接实际文件和学习顺序。

## Task 5: 验收

- [x] 运行全部测试、全部离线示例、源码编译和 import 边界检查。
- [x] 验证 start.cmd --help/--demo、start.ps1 --resume、中文空格路径与缺环境提示。
- [x] 构建并独立安装 wheel，在项目外临时目录运行测试、演示、恢复及内置技能检查。
- [x] 写入 docs/verification.md，更新清单，确认原课程仓库状态不变；明确未验证真实 API 和其他操作系统。

## 最终结果

全部步骤完成。源码与独立 wheel 安装环境均为 150 passed；19 个离线学习示例通过。启动脚本未改写，原课程仓库保持干净；验证记录见 docs/verification.md。交叉审查发现的停止边界、调度权威请求、MCP 路由绑定等问题已修复并回归。未执行项目 Git 提交或真实模型 API。
