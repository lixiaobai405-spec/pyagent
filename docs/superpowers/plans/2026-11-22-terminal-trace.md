# Terminal Trace Implementation Plan

**目标** 在现有终端展示实时执行过程，退出后通过轮次和步骤回看，并查询该轮次的用量。

**结构** 用量轮次建立追踪上下文。工具执行器管理步骤，Shell 向同一步骤发送输出和结束状态，后台命令显式携带步骤。终端和历史文件分别消费事件。

- [x] 在 `mechanisms/trace/` 实现按轮次追加的 JSONL 存储、终端渲染、脱敏和离线查询。测试覆盖失败筛选、输出详情、损坏记录和跨进程加锁。
- [x] 在 `tools/executor.py`、`tools/shell.py`、`mechanisms/permissions.py` 和 `mechanisms/background.py` 接入步骤和命令生命周期。测试确认输出在命令退出前可见，拒绝、超时和中断都有独立状态，后台步骤归到原轮次。
- [x] 在 `core/session.py`、`core/loop.py`、`bootstrap.py`、`commands.py`、`cli.py` 接入轮次、行动说明和查询。复用 `UsageService` 的轮次汇总，在独立进程中使用缺失的配置文件验证离线查询。
- [x] 添加中文机制说明、离线示例和行为测试。全量测试 352 项通过，源码编译检查、差异检查和离线示例均通过。
