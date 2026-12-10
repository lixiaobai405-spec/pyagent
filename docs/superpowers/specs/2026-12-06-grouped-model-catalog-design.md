# 模型清单扩充与按服务商选择

- **日期**　2026-12-06
- **状态**　设计已确认（Q1–Q6），已实现并通过离线验收，本机清单迁移完成
- **依据**　[讨论确认](../../discussions/2026-12-06-grouped-model-catalog.md) · [原模型切换设计](2026-12-05-openai-model-switching-design.md)
- **实施计划**　[任务、离线验证与本机迁移](../plans/2026-12-06-grouped-model-catalog.md)
- **交付记录**　[模型清单扩充与按服务商选择](../../progress/0021-grouped-model-catalog.md)

## 首批清单

OpenAI 组选用截图里的四个模型。下列简称按模型代际区分两个 Sol，供启动和终端快捷切换使用。四项共用同一个 OpenAI Responses 官方端点、已有项目密钥的引用和专属代理。

| 显示模型 | API 模型 ID | 简称 |
| --- | --- | --- |
| GPT-6.2 Sol | `gpt-6.2-sol` | `openai-sol-62` |
| GPT-6.2 Astra | `gpt-6.2-astra` | `openai-astra-62` |
| GPT-6.1 Terra | `gpt-6.1-terra` | `openai-terra-61` |
| GPT-6.1 Sol | `gpt-6.1-sol` | `openai-sol-61` |

官方资料列出四款模型的 Responses 和工具调用支持。用户自己的 API 项目权限、模型输出和实际用量由后续授权的线上验收确认。[GPT-6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) · [GPT-6.2 Astra](https://developers.openai.com/api/docs/models/gpt-6.2-astra) · [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) · [GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol)

本机清单启用以上四项，并将原 `openai-luna` 移出清单。Luna 的离线历史、既有测试和项目验收记录继续留存。查阅已保存会话使用现有离线入口，续接仍以匹配的模型身份为前提。设计定稿时，本机登记目录未发现已保存的 Luna 会话。现用 MiMo 配置作为独立一组显式登记，裸 `pyagent` 继续使用原启动默认值。

## 连接配置与兼容

用户级 `models.toml` 可添加 `[providers.openai]` 和 `[providers.mimo]`。每份服务商连接包含协议、端点、凭据来源与适用的代理。共享写法下，每个 `[models.<简称>]` 用 `provider` 引用这份连接，并声明 `model`。备用和评估模型继续属于单个模型条目。

旧式完整模型条目仍由本条目提供整套连接。同一清单可以混用完整条目与共享条目。连接字段必须来自单一来源。部分连接覆盖会收到条目及字段提示，以免服务地址、凭据或代理意外混用。解析后的连接继续校验官方 OpenAI 端点、Responses 协议和专属代理，MiMo 连接沿用已有规则。分享清单时保留凭据引用，实际密钥在本机指定的来源解析。

`model_profiles.py` 统一负责读取、解析共享连接、校验并生成模型条目。模型启动、终端切换与会话续接共用解析结果。旧会话继续按协议、规范化端点和模型 ID 核验身份。

## 终端选择与配置错误

`/model` 读取本机模型清单，按 `provider` 分组，显示当前模型、简称和模型 ID。可选条目使用跨组统一编号。编号绑定到本次菜单的条目，回车返回会话。输入编号和 `/model use <简称>` 都进入现有问答预览及确认流程，成功后在同一终端创建新的会话。确认时若所选模型身份已变，终端提示重新选择。

单个模型或服务商连接的错误限制到对应条目，菜单标明条目和错误字段，其余有效条目可选。`models.toml` 本身无法解析时提示文件错误，保留当前会话。菜单只用本地清单及连接字段的结构校验。密钥在用户选择模型后才从对应来源读取。离线历史、用量和追踪查询继续走现有路径。

## 离线验收

- 用临时模型清单验证四个 OpenAI 模型共用连接，MiMo 与 OpenAI 各用自己的凭据来源和代理策略。覆盖新旧条目混用、部分覆盖、连接表缺失和局部错误。
- 用模拟客户端验证分组、统一编号、回车取消、快捷切换、菜单打开后条目变化、问答预览和旧会话按身份续接。普通默认启动仍沿用现有设置。
- 迁移本机清单时先保留原文件的备份。核对候选列表包含这四个 OpenAI 模型和登记的 MiMo，并确认 `openai-luna` 已移出。真实请求单独授权后再做，当前只确认官方 API 支持情况。
