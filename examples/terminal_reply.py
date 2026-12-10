"""Render a sample reply locally without calling a model."""

from python_agent.infrastructure.reply_display import print_reply


REPLY = r"""# 项目简介 · Spring Petclinic

## 技术栈

| 项目 | 内容 |
| --- | --- |
| 框架 | **Spring Boot** · Java |
| 构建 | Maven / Gradle |
| 模板 | `src/main/resources/templates/fragments/layout.html` |

## 启动命令

```powershell
.\mvnw.cmd spring-boot:run
```
"""


if __name__ == "__main__":
    print_reply(REPLY)
