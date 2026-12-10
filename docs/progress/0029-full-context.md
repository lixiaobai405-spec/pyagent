# 0029 主模型默认接收完整工具正文

2026-12-07。普通会话保留已有消息和工具正文，关闭自动预算裁剪、归档指针替换、自动摘要和超限后的压缩重试。用户可以手动执行 `/compact`。不传范围的 `read_file` 与 `read_artifact` 返回完整文本，前台和后台 Shell 完成结果均移除 50,000 字符限制。历史上已保存的摘要或预览沿用原格式，已有归档可以显式回读。[机制说明](../mechanisms/context.md#默认完整输入与手动压缩)

175 项定向测试通过。离线示例验证了 234,000 字符正文。直接在 Petclinic 原目录运行真实 Sol，45 个已执行的工具结果在 29 次请求中累计比对 807 次，文本全部相等。Sol 修改了 6 个文件，指定的 43 项 Java 测试在跳过格式校验时通过。普通 Maven 命令仍在格式阶段失败。[实测与核对记录](../petclinic-dev/2026-12-07-petclinic-full-context-sol.md)

pyagent 全量测试 871 项通过，1 项失败。单独复跑也能复现：`test_core_does_not_import_concrete_mechanisms` 检出 `core/prompts.py` 直接导入 `mechanisms.memory.retrieval.TurnRecall`。该依赖位于已有记忆召回实现，本次完整输入修改未触及此处。
