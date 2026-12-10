# 0031 单程序执行、项目验收回执和后台等待

2026-12-07。Shell 新增可选参数数组和显式日志归档。命名检查可声明必跑项和当前报告，主循环在结案前校验回执。后台等待保留原任务编号、退出码和一次完成通知。未指定归档的工具正文按完整上下文传递。[执行与验收](../mechanisms/verification.md) · [后台等待](../mechanisms/background.md)

191 项定向测试和两个离线示例通过。DeepSeek Flash 使用 `no-prompt` 在 Petclinic 原目录复现外层 PowerShell 退出 0 与单程序退出 7 的差异，并完成真实后台 Maven、独立通知后继续派发、归档尾部回读及命名验收。国际化 2 项通过，MySQL 2 项因 Docker 不可用跳过。隔离夹具覆盖退出 0 但报告失败、无关检查通过、复跑后通过，九关整体回归与费用对照未纳入本次实测。[实测与归档](../petclinic-dev/2026-12-07-pyagent-deepseek-execution-results.md)
