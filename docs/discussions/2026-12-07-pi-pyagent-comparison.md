# Pi 与当前 pyagent 的机制对比

- 类别：架构与开发方向
- 状态：待讨论
- 更新日期：2026-12-07
- 核查范围：当前本地工作树，其中 pyproject.toml 标记版本 0.2.0。仅静态核查，未执行两套 Agent，也未读取真实配置或运行数据。

## 关键差异

| 方面 | 当前 pyagent | Pi |
| --- | --- | --- |
| 设计取向 | 从 learn-claude-code 演进，核心循环依赖显式注入，各机制有中文说明和模拟模型示例 | 可扩展的终端 Agent，公开扩展、SDK 和 RPC |
| 会话内容 | 默认临时；持久会话按完成轮次存 context.json、history.jsonl 和元数据；选择指定问答并预览重建，以独立会话保存来源 | 默认持久化，JSONL 节点与父节点构成树；可在同一文件切换分支，也支持复制到新会话；模型使用当前分支 |
| 压缩 | 以序列化字符量估预算，先裁剪和归档冗长工具结果，必要时摘要；保留当前权威请求 | 以模型上下文窗口和 token 预留控制压缩，保留近期消息，旧内容留在会话树；扩展可变换上下文与压缩 |
| 模型 | Anthropic Messages、OpenAI Chat Completions、OpenAI Responses 三种适配；终端切换会预览并交接至新会话 | 多供应商目录、定制提供商；可在当前会话内切换 |
| 工具及权限 | 权限、路径、Shell 和 MCP 规则由宿主执行器检查，终端可按条件审批。终端审批不等于系统沙箱 | 可用扩展拦截工具调用；系统隔离默认取决于运行环境 |
| 记忆和执行追踪 | 工作区 Markdown 记忆可管理并按会话排除；终端可按轮次和工具步骤回查 | 参考公开扩展接口和事件流；会话支持流式 JSON 及 RPC，另有 TypeScript SDK |
| 接入 | Python AgentSession、CLI、可选 Textual 界面、工作区 MCP 设置与内部钩子 | 扩展可以注册工具和命令、订阅生命周期、变换模型上下文及定制终端界面 |

实例：同一段聊天想试两个方案，Pi 用 /tree 回到分叉点；pyagent 的 /context rebuild 可从完整会话里选择不相邻的问答，保留所选问答来源并开一个新会话。两种方式适用于不同的整理需求。

## 后续参考

保留当前 pyagent 作为自定义机制的主体。可优先参考 Pi 的上下文用量可见性与事件接口：记录规则、历史、工具结果和记忆占用的预算，以及筛掉或归档了哪些内容。当实际需要保留同一起点的多个分支时，再单独讨论会话树。此处是建议，同一轮没有变更运行功能。

本地依据：[架构](../architecture.md)、[会话](../mechanisms/conversation_sessions.md)、[上下文](../mechanisms/context.md)、[记忆](../mechanisms/memory.md)、[权限](../mechanisms/permissions.md)、[终端追踪](../mechanisms/terminal_trace.md)、[模型切换](../mechanisms/model_switching.md)。

Pi 依据：[工作原理](https://docs.pi.dev/latest/how-pi-works)、[会话](https://docs.pi.dev/latest/sessions)、[压缩](https://docs.pi.dev/latest/compaction)、[扩展](https://docs.pi.dev/latest/extensions)、[RPC](https://docs.pi.dev/latest/rpc)、[仓库](https://github.com/earendil-works/pi)。