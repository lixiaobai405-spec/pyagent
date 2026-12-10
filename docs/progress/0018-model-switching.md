# 0018 · OpenAI 专属代理与终端模型切换

**完成范围**　用户数据目录下的 `models.toml` 提供 MiMo 和 OpenAI 等命名配置。`--model` 可以与 `--env-file` 共用。命名模型独立解析凭据、端点和附属模型，官方 OpenAI 使用专属代理。交互中的 `/model use` 按预览确认创建同工作区的新会话，可选择带入完整问答、补充说明和记忆授权。`open` 和 `continue` 按已保存的模型身份自动解析配置，旧会话可沿用匹配的 `--env-file`。

**验证结果**　基线全量 561 项通过。阶段一 118 项离线组合验证通过后启动阶段二，两种 Windows 启动器均用临时清单完成启动和退出。最终全量 **649 项通过，78.18 秒**。独立复核、离线示例、源码编译和补丁检查完成。覆盖凭据隔离、代理故障、问答选择、交接回滚、原子发布中断、未确认结果重试和旧会话续接。

**线上验收**　2026-12-06 用户用 `pyagent --model openai-luna` 完成 `gpt-6-luna` 的真实文本问答。截图显示该轮两次模型请求均完成，工具执行为零，用量有记录，费用未知。真实工具往返及 OpenAI 组织额度变化待验收。

[机制与用法](../mechanisms/model_switching.md) · [正式设计](../superpowers/specs/2026-12-05-openai-model-switching-design.md) · [实施计划](../superpowers/plans/2026-12-05-openai-model-switching.md) · [验收记录](../verification.md#openai-专属代理与终端模型切换2026-12-05)
