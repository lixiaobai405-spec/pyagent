# 单程序执行与项目验收

在普通会话里可以说「用 `builtin:verify-change` 验收这次改动」。该技能根据项目配置选择命名检查或已有的测试、静态检查和构建命令，并按实际回执给出结论。[内置技能](skills.md#随包提供与按需添加)

## 执行单个程序

`bash` 在省略 `arguments` 时执行 Shell 脚本，Windows 使用 PowerShell 7。要验收一个程序，传入可执行文件名及字符串数组，空数组也表示单程序模式。Windows 的 `.cmd` 和 `.bat` 使用系统 `cmd.exe`，保留 Maven 的 `-Dtest=A,B` 这类参数。需要管道、重定向或外层脚本自定义退出码时，使用脚本模式并由脚本显式传播目标程序的退出码。

```json
{
  "command": ".\\mvnw.cmd",
  "arguments": ["-B", "-Dtest=I18nPropertiesSyncTest", "test"],
  "run_in_background": true,
  "output_mode": "archive"
}
```

单程序回执包含工作目录、执行模式和进程退出码。后台派发返回任务号，完成通知带同一任务号与回执。启用集中存储后，显式归档会在回执中返回 `artifact` 和 `output_chars`；调用 `read_artifact` 可传字符起点和长度，省略则返回全文。如归档写入失败，回执记录错误，工具返回原结果。默认直接返回完整输出。[后台等待](background.md) · [完整上下文](context.md)

## 声明项目必跑项

在项目根放置 `.pyagent/verification.toml`，启动新会话以读取配置。下面以 Windows 上的 Petclinic 为例。多个检查各用独立名称，测试报告填写 Maven Surefire 的相对路径，支持多个精确文件。

```toml
[checks.i18n]
command = '.\mvnw.cmd'
arguments = ["-B", "-Dtest=I18nPropertiesSyncTest", "test"]
reports = ["target/surefire-reports/TEST-org.springframework.samples.petclinic.system.I18nPropertiesSyncTest.xml"]
inputs = ["pom.xml", "src/main/resources/messages", "src/test/java/org/springframework/samples/petclinic/system/I18nPropertiesSyncTest.java"]
required = true
allow_skipped = false
```

`verification_status` 列出检查及本轮状态。`verify_project(name, run_in_background=false, output_mode="full")` 通过普通 Shell 审批路径执行配置中的单程序命令。回执含运行编号、命令、退出码、报告及测试计数。配置中的 `reports` 可省略，此时按退出码判定，例如用于编译检查。

| 状态 | 判定 |
| --- | --- |
| `not_run` | 本轮没有该次检查的进程回执。 |
| `running` | 命令正在运行，完成后通过正常通知回报。 |
| `failed` | 进程退出非零，或本次生成的报告有失败或错误。 |
| `incomplete` | 必须更新的报告缺失、陈旧、无法解析，或本次报告无用例。 |
| `skipped` | 所有用例跳过，或仅部分跳过但该检查未允许跳过。报告中的跳过原因按文件分组，记录在 `skipped_reasons`。 |
| `stale` | 检查开始以后，声明的输入发生内容或成员变化，或无法再次核对。 |
| `passed` | 退出码为零，已配置的报告有效且通过跳过规则。 |

`pyagent --verify "完成任务并验收"` 或 `session.submit(prompt, require_verification=True)` 在第一次模型请求前启用门禁。至少需要声明一个必跑检查。普通会话可以继续按需调用 `verify_project`，首次调用后即启用本轮门禁。待完成的后台检查先等正常通知，缺失、过期或失败的必跑项会提示模型处理一次。若仍缺证据，宿主以 `verification_incomplete` 结束本轮。独立 Shell 的成功结果无法替代命名检查。进入下一次用户请求重新计数。

`inputs` 声明项目根目录相对路径，可填单个文件或目录。目录递归核对文件成员和内容。检查开跑时、报告完成后和结案前核对。回执列出前 20 个变化路径和总数。省略 `inputs` 的检查仅依据执行及报告，适用于外部环境或非文件输入。选择范围时应包含构建参数、相关源文件和测试文件，避开该检查自身生成的报告及构建产物。

Surefire 报告新鲜度结合文件信息和内容摘要。同工作目录的会话内后台命令与命名检查错开执行，外部运行器不受会话管理。

## 离线示例

```powershell
.\.venv\Scripts\python.exe -m examples.execution_receipts
```

示例在临时工作区用本地 Python 生成报告。两次进程都退出零，第一次报告有失败，第二次重跑通过。
