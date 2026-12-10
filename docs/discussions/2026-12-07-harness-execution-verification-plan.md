# pyagent 执行与验收优化实施计划

2026-12-07。方案及次序来自 [九关复盘](2026-12-07-nine-gate-pyagent-retrospective.md)。用户已授权按该次序实施，真实模型测试切换到 `deepseek-flash`，仍在原 Petclinic 工作区使用 `no-prompt`。

- [x] **P0 执行回执**。在 `tools/shell.py` 增加显式参数执行，沿用权限和后台派发路径。真实子进程返回 7 时，单程序模式回执为 7。实际 Windows Maven Wrapper 运行通过。
- [x] **P0 项目验收**。使用 `.pyagent/verification.toml` 声明检查和报告。实测进程码 0 仍可因失败报告而未通过，另一个检查通过后失败仍有效，重跑生成新报告后通过。回归覆盖陈旧报告和跳过原因。
- [x] **P1 后台等待与审批回归**。宿主按任务编号限时等待，主循环完成通知只投递一次。真实模型收到独立事件通知后能够直接派发下一条命令。
- [x] **P2 大输出引用**。显式归档保存完整结果，默认输出正文直接进入上下文。真实 Maven 的 6,700 字符输出以 312 字符回执进入通知，DeepSeek Flash 从归档读取末尾。
- [x] 离线回归与真实模型复测结果已入档。实施接口、示例和项目进度已同步。[接口](../mechanisms/verification.md) · [实测](../petclinic-dev/2026-12-07-pyagent-deepseek-execution-results.md)
