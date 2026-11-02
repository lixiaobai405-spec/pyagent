# 按机制拆分的确认设计

用户已确认按聊天中的目录方案实施，保留现有功能和一键启动，每机制增加中文说明与学习示例，完成后运行测试验证。此次不再请求重复确认，不进行项目 Git 提交或真实 API 调用。

实际结构见 [architecture.md](../../architecture.md)，执行清单见 [实施计划](../plans/2026-11-02-mechanism-refactor.md)。

## 必须满足

- 普通 Python 包导入，移除巨型 harness 和动态模块全局变量注入。
- 小机制单文件、大机制按数据/存储/服务/工具职责拆分，不建立另一套巨型宿主。
- ModelClient/ModelResponse 隔离 SDK；Tool 同时声明 schema 和 handler。
- 机制状态属于实例，依赖由 bootstrap 显式创建；任务与团队通过显式回调协作。
- 保留 CLI、start.cmd/start.ps1、数据格式、权限、事件、恢复、Goal 语义。
- 中文说明与正式组件学习例子逐机制对应，默认离线、临时工作区。
- 保留初版 49 项行为验收，新增机制、恢复、学习示例和独立安装验证。

## 验收证据

完整测试、离线示例、构建安装、一键脚本与未验证边界写入 `docs/verification.md`。初版历史记录保存在 `docs/history/2026-11-02-initial-verification.md`。
