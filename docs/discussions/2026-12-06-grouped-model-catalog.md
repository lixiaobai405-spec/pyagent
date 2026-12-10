# 模型清单扩充与按服务商选择

- **类别**　功能改进
- **状态**　已实现，本机保留 GPT-6.2 Sol、GPT-6.1 Terra 和 MiMo
- **更新日期**　2026-12-06
- **设计文档**　[模型清单扩充与按服务商选择](../superpowers/specs/2026-12-06-grouped-model-catalog-design.md)
- **实施计划**　[任务、离线验证与本机迁移](../superpowers/plans/2026-12-06-grouped-model-catalog.md)
- **交付记录**　[模型清单扩充与按服务商选择](../progress/0021-grouped-model-catalog.md)
- **线上验收**　[专属代理、短问答、`read_file` 和用量](../verification.md#openai-专属代理线上验收2026-12-06)

## 设计讨论时核实的现状

- 用户通过 `pyagent --model openai-luna` 完成了项目内的真实文本问答。[验收记录](../progress/0018-model-switching.md)
- 本机清单目前只登记 `openai-luna`，尚无用于终端切换的 MiMo 简称。
- 当前 `models.toml` 已支持为同一 `provider` 添加多个模型简称。各条目分别提供端点、协议、凭据来源和所需代理。`/model` 按条目逐行显示，`/model use <简称>` 进入现有预览和切换流程。默认 `.env` 的模型可通过显式登记一份对应条目进入清单。[模型配置](../../src/python_agent/model_profiles.py#L74) · [终端模型命令](../../src/python_agent/model_cli.py#L79)
- 可先复制当前 OpenAI 条目，只修改模型简称和模型 ID，例如 `openai-sol` 对应 `gpt-6.2-sol`。官方目录确认该模型支持 Responses 和函数工具调用，当前用户项目的访问权限需实际验证。[GPT-6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol)

## 第一轮已确认

1. **清单范围。** `/model` 只显示本机登记的 Agent 模型。MiMo 的常用默认模型可显式登记到同一份清单以供切换。清单读取在本地进行。
2. **终端选择。** `/model` 按 `provider` 分组，显示当前模型和各候选的简称、模型 ID，并支持输入全局编号选择。回车返回。编号与本次显示的清单绑定。继续支持 `/model use <简称>`，两种选择共用已确认的问答预览、新会话创建与续接边界。
3. **配置复用。** 在 `models.toml` 增加可选的服务商连接配置。同一服务商的模型引用同一份端点、协议、凭据来源和代理，模型各自保留简称和模型 ID。兼容现有平铺条目及原会话的身份校验。模型分组依据 `provider`。[项目词汇表](../../GLOSSARY.md)

## 第二轮已确认

4. **旧写法和共享写法如何共存。** 同一份 `models.toml` 可以同时包含旧式完整 `[models.<简称>]` 和引用 `[providers.<服务商>]` 的新条目。完整旧条目继续使用它自身的一整套连接。新条目通过 `provider` 获取整套连接字段。某模型只填写部分连接字段时提示补齐或改成共享写法。备用模型与评估模型仍可逐条配置。[当前连接解析](../../src/python_agent/model_profiles.py#L154)
5. **局部配置错误如何展示。** 单个模型或服务商配置有误时，暂停受影响的选项并指出条目和字段。有效模型继续可查看和选择。菜单只校验本地配置结构，选择后解析对应凭据。TOML 语法错误导致整份文件无法读取时，菜单报告文件错误。编号引用本次菜单显示的简称和身份，确认前检测所选项的模型身份变化。[当前清单读取](../../src/python_agent/model_profiles.py#L101) · [当前切换检查](../../src/python_agent/model_cli.py#L79)
6. **首批模型。** OpenAI 组选用 `gpt-6.2-sol`、`gpt-6.2-astra`、`gpt-6.1-terra`、`gpt-6.1-sol`，从本机启用清单移除 `openai-luna`。MiMo 组保留当前常用模型，普通 `pyagent` 启动沿用当前默认配置。2026-12-06 核对本机会话元数据时有零条已保存的 Luna 会话。Luna 的历史验收记录保留。四款新模型的项目权限和工具闭环待验收。[模型表](../superpowers/specs/2026-12-06-grouped-model-catalog-design.md#首批清单) · [现有线上验收](../progress/0018-model-switching.md)

## 验收后的本机清单

2026-12-06 用户确认移出 GPT-6.2 Astra 和 GPT-6.1 Sol。本机 `/model` 现显示 `openai-sol-62`、`openai-terra-61` 和 `mimo-flash`。共享连接沿用原配置。[清单备份和离线检查](../progress/0021-grouped-model-catalog.md)

精简后在临时工作区复验实际 CLI。输入编号 `1` 从 MiMo 切到 GPT-6.2 Sol，输入 `3` 切回 MiMo。两次均按预览带入所选问答。退出后两种会话均按保存的模型续接。[终端复验结果](../verification.md#精简后终端往返与续接2026-12-06)

随后用真实 API 走完相同的编号往返，核对了带入问答和自动续接。MiMo 在原流程的续接中未原样复述测试码，用独立临时会话补测一次通过。四次请求的响应与用量已记录。[真实 API 复验](../verification.md#真实-api-终端往返与续接2026-12-06)

再次用真实 API 在同一个临时工作区完整复验，切回 MiMo 时同时带入原始问答和 Sol 的问答。退出后自动续接 MiMo 并原样复述测试码。全程三次请求，无需补发。[同一工作区复验](../verification.md#同一临时工作区带入两条问答并续接2026-12-06)
