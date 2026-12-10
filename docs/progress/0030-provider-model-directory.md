# 0030 厂商模型目录与 DeepSeek

2026-12-07。模型清单按 OpenAI、MiMo 和 DeepSeek 分目录管理。厂商目录的 `.env` 保存本机凭据，Agent Home 可以覆盖指定字段。命名模型的有效连接有 `proxy_url` 时使用对应代理，省略时直连，两种方式都忽略环境代理。`/model` 显示连接方式并提供 DeepSeek Flash 与 Pro 两个入口。[配置说明](../../model/README.md)

94 项定向测试和离线切换示例均通过。本机清单识别出两项 OpenAI 代理和三项 MiMo、DeepSeek 直连。DeepSeek Flash 从 Petclinic 工作区发起一次真实问候并返回文本，Pro 与真实工具调用留待单独验证。[Petclinic 开发记录](../petclinic-dev/2026-12-06-model-directory-deepseek.md)
