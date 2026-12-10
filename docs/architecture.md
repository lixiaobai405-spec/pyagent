# 机制拆分后的架构与目录

目标是让读者单独打开某个机制，就能找到它的数据结构、状态变化、持久化和工具入口。每个机制拥有实例状态，主循环按明确顺序调用，不再加载随机模块或修改模块全局变量。

## 目录与职责

```text
src/python_agent/
├── __main__.py          包启动入口
├── cli.py               参数、终端交互、单次任务与离线演示
├── commands.py          斜杠命令解析
├── config.py            显式配置读取
├── bootstrap.py         创建组件、传入依赖、注册工具
├── session.py           稳定的公开会话入口
├── session_cli.py       工作区与会话的本地管理入口
├── core/
│   ├── models.py         消息、调用、结果和会话状态
│   ├── loop.py           单轮执行与停止判断
│   ├── session.py        历史、命令、事件与生命周期
│   ├── events.py         三类异步结果的投递与调度确认
│   └── prompts.py        按当前状态组装系统提示词
├── llm/
│   ├── client.py         ModelClient Protocol
│   ├── anthropic.py      SDK 认证、响应转换
│   └── recovery.py       重试和降级状态
├── tools/
│   ├── base.py           Tool 将 schema 与 handler 放在一起
│   ├── registry.py       统一工具目录
│   ├── executor.py       权限/hooks/执行/错误处理
│   ├── files.py          文件工具
│   └── shell.py          PowerShell/系统 shell 与进程清理
├── infrastructure/
│   ├── workspace.py     路径边界
│   ├── locking.py       跨平台文件锁
│   ├── agent_home.py    用户数据目录、工作区登记与数据位置
│   └── console.py       终端输入输出
├── mechanisms/
│   ├── hooks.py, permissions.py, todos.py, skills.py
│   ├── subagents.py, background.py, worktrees.py
│   ├── conversations.py 会话元数据、提交轮次和写入锁
│   ├── context/         budget、outputs、compaction
│   ├── memory/          models、store、retrieval、consolidation
│   ├── tasks/           models、store、service、tools
│   ├── scheduler/       cron、store、service
│   ├── teams/           models、mailbox、protocols、teammate、tools、service
│   ├── mcp/             client、adapter、mock_servers
│   ├── workflow/        models、registry、runner、primitives、journal、runtime、schema、tools、samples
│   └── goals/           models、evaluator、controller
└── builtin_skills/      内置技能与参考文件
```

`llm/translate.py` 持有协议翻译（工具、消息与响应），`llm/providers.py` 是按 `MODEL_PROTOCOL` 选择的静态注册表；`bootstrap.py` 只依赖 `ModelClient`。

简单机制保留单文件，较大机制按实际职责拆成子目录。`teams/service.py` 是团队公开入口，真正的队友循环在 `teammate.py`；`workflow/runtime.py` 管理一次运行，编排原语、日志与校验在各自文件中。没有用巨型 service 文件替代原巨型 harness。

## 组装与依赖

```text
cli -> 公开 AgentSession -> core/session -> core/loop
             |
             -> bootstrap -> 创建各服务实例、注册工具、注入回调

机制 -> core/models + tools/base + infrastructure
主循环 -> 注入的服务接口，不导入具体机制
llm/anthropic -> 将 SDK 响应转换成 core/ModelResponse
```

Dependency injection（依赖注入）的例子：`MemoryRetriever(store, model)` 直接声明“检索记忆需要存储和模型”；测试传入 `FakeModel`，真实运行的具体类由 [`llm/providers.py`](../src/python_agent/llm/providers.py) 按 `Settings.protocol` 选择（`AnthropicModel` 或 `OpenAIModel`），检索算法本身不用切换实现。

`AgentComponents` 是可读的依赖图清单，不承载一套万能宿主逻辑。状态分别属于 `SessionState`、`TaskService`、`BackgroundManager`、`Scheduler`、`TeamService` 等实例。任务系统不反向导入团队，用审批 guard 和 assignment_changed 回调在组装时连接两者。

## 一轮执行

1. Session 解释用户命令，把请求加入历史。
2. Loop 注入调度、后台和团队事件，准备上下文并组装提示词。
3. 模型适配器返回统一的 ModelResponse。
4. 有工具调用时，Executor 先运行权限钩子，再执行，最后写入逐一配对的 tool_result。
5. 无工具调用时，Goal 检查已有证据；需要继续则回同一循环，后台仍运行则 defer。
6. 本轮结束时提取可持久记忆、释放已完成任务租约、返回结果。

定时任务只有在主模型接受本轮输入后才确认；模型失败或停止则恢复未确认交付。后台通知只消费一次。压缩后的正文把用户请求与不可信摘要分开，输出文字单独累计，避免历史缩短导致最终答案丢失。

调度请求注入后会更新 `SessionState.active_request`，以便等待后台期间执行 `/compact` 仍保留权威要求。新的普通用户输入开始一个新的有效请求；`/goal` 查询、`/tasks`、`/compact` 等直接命令不会重置当前请求，Goal 条件另外保存在 GoalController 中。

## 兼容与测试

`start.cmd`、`start.ps1` 和原 CLI 参数继续使用。任务、记忆、邮箱、定时任务和 Workflow 的持久格式不变；不需要数据库 migration（迁移）。旧集中源码移出发布目录，备份只保存在本机 `.venv/refactor-baseline/`。

`tests/core/` 验证顺序和边界；`tests/tools/` 验证工具执行；`tests/mechanisms/` 验证单独机制；`tests/integration/` 保留初版行为回归、CLI 与全部离线学习示例。查看 [学习路线](learning-guide.md) 开始阅读。
