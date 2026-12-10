# 关闭自动裁剪后的 Petclinic 实测

2026-12-07，直接在原 Petclinic 工作区运行真实 `gpt-6.2-sol`，沿用主人全名顺序字符检索任务。29 次主请求后正常结束，产生 6 个文件的实际修改。上轮 15 次归档回读中有 6 次在下一请求只剩 1,000 字符预览，本轮归档读取为 0。[上轮逐次回放](2026-12-07-petclinic-artifact-read-replay.md)

## 怎样核对模型输入

在工具执行后记录返回的文本，在每次调用 `client.responses.create` 前按调用 ID 取出对应的 `function_call_output`，逐字符比较。每次请求也重新比较更早的结果，能发现某个结果刚返回时完整、几轮后才被缩短的情况。45 个已执行工具的结果共比较 807 次，差异为 0。证据止于客户端送出的内容。[逐步动作及请求核对记录](2026-12-07-petclinic-full-context-actions.jsonl)

| 主请求 | 请求中已核对的工具结果 | Sol 接下来的动作 |
| --- | --- | --- |
| 3 | 9 项，共 42,382 字符。含仓储 2,392、控制器 8,021、结果模板 2,483、查找模板 1,184、服务测试 10,303、控制器测试 11,978 字符，六个文件均为全文 | 检查格式插件、数据库和相关调用 |
| 7 | 20 项，共 53,607 字符，超过先前的 50,000 字符上下文预算 | 发出首批两次编辑，修改 `OwnerRepository.java` 和 `findOwners.html` |
| 8 至 23 | 既有工具正文继续逐次核对 | 修改控制器、分页模板和两个测试类，随后运行 Maven |
| 24 至 29 | 最后一次包含 45 项已执行工具的结果，共 73,826 字符 | 检查差异，复核格式错误，定向格式化后再次执行测试，给出最终回复 |

工具执行共含 15 次 `edit_file`、12 次前台 Shell、9 次文本搜索、7 次文件读取、2 次文件匹配。另外有一次后台 Maven 派发在审批环节失败，没有进入工具执行后的比对，Sol 随后改用前台运行。逐步记录中的 `step` 按已进入执行的工具编号，完整追踪还包含上述失败事件。部分 Shell 命令由模型自行用 `Select-String` 过滤，因此逐字符比对的对象是该命令实际返回的文本。

## 修改与测试

对比开跑前后 `src`、`pom.xml` 和 `.mvn` 范围的 109 个文件。六项内容差异分别在 `OwnerRepository.java`、`OwnerController.java`、`findOwners.html`、`ownersList.html`、`ClinicServiceTests.java` 和 `OwnerControllerTests.java`。改动留在原工作区。实现涉及全名按序字符查询、搜索条件随分页传递和配套测试。

标准定向 Maven 命令在首次代码修改前已被 `spring-javaformat` 拦住，最终常规复跑也在格式阶段失败。Sol 显式使用 `-Dspring-javaformat.skip=true` 后构建成功，最终 Surefire XML 记录 `ClinicServiceTests` 26 项、`OwnerControllerTests` 17 项，失败、错误、跳过均为零。此次验证覆盖指定的两个测试类。

本轮设置前台 `no-prompt`，关闭记忆、联网工具和备用模型，未启用 Goal 或团队。40 次主请求上限实际使用 29 次，输入 579,931 token，输出 8,828 token，费用未知。一次实测确认了模型收到全文后确实执行了修改，无法据此认定历史上所有停滞均由裁剪造成。在 Petclinic 目录用 `pyagent --trace-history c6db803e6da5456399abb283930f8ad0` 可回查终端追踪。

## 原始提示词验收

| 要求 | 核对结果 |
| --- | --- |
| 全名字符按序、可跳字、忽略大小写、去首尾空白 | H2 实际查询覆盖 George Franklin 的全部七个指定正反例，也覆盖带空白的混合大小写输入。真实存入带 `%`、`_`、`!` 的姓氏后，包含这些字面字符的查询只匹配指定主人。 |
| 兼容原入口与搜索标签 | 查找表单继续提交 `GET /owners?lastName=...`，复用 `#{name}`。新增和编辑共用表单仍使用 `#{lastName}`。控制器测试验证空查询、多条列表、无命中回表单、单条跳详情。 |
| 先过滤、再分页、翻页保留搜索词 | H2 按绑定参数查询，搜索 `E` 的两页分别有 5 和 4 条记录。控制器测试检查渲染出的前后翻页链接，跟随含特殊字符的第 2 页链接，再验证仓储收到原搜索词。 |
| 定向验证与兼容性范围 | H2 的查询测试与控制器测试共 43 项通过，运行时跳过格式检查。修改前和最终普通 Maven 命令均在 `spring-javaformat:0.0.47:validate` 报同一批 23 个文件，例如 `Person.java`、`OwnerController.java`、`OwnerRepository.java`。MySQL、PostgreSQL 未实跑。页面预览是提示词中的可选补验。 |
| 限定范围并保留学习批注 | 109 个受监测文件中仅 6 个搜索相关文件变化。与旧源码归档对照，仓储和控制器中解释旧前缀查询、按方法名生成查询的中文批注有改写或合并。若按逐字保留验收，此项未完全达成。 |

本次复核依据源码、Surefire 测试报告和运行追踪。现存追踪不含 Sol 最终自然语言回复的全文，因此能核实命令与结果，无法核实它在回复里是否逐项说明了这些边界。[原始提示词](2026-12-07-owner-ordered-name-search-prompt.md#可粘贴给-pyagent-的提示词)

## 46 次工具调用明细

按原始追踪编号。主请求是发出该工具调用的请求，同一请求可以产生多项调用。末列为执行后记录并在下一次主请求逐字符匹配的返回字符数。第 20 步止于后台审批，未进入执行后的比较。第 29 次主请求收尾，工具调用为零。

对于连续的 `edit_file`，日志记录了每一步的文件名、成功状态和返回长度，未保存 `old_text`、`new_text` 或各步完成后的文件快照。同一文件的多次修改按步列出，代码内容按可核实的合计结果说明。下表中的标准定向命令是 `.\mvnw.cmd '-Dtest=ClinicServiceTests,OwnerControllerTests' test`。

| 步骤 | 主请求 | 工具 | 实际动作与结果 | 返回字符数 |
| ---: | ---: | --- | --- | ---: |
| 1 | 1 | `bash` | 运行 `git status --short`，列出开工前已有的未提交改动。 | 2083 |
| 2 | 1 | `search_text` | 搜索 `findByLastName`，定位旧姓氏查询及其引用。 | 2412 |
| 3 | 1 | `glob` | 用 `**/*[Oo]wner*` 枚举 Owner 相关文件。 | 1526 |
| 4 | 2 | `read_file` | 通读 `OwnerRepository.java` 的 62 行，查看旧的姓氏前缀查询。 | 2392 |
| 5 | 2 | `read_file` | 通读 `OwnerController.java` 的 188 行，查看搜索入口、分页和跳转。 | 8021 |
| 6 | 2 | `read_file` | 通读 `ownersList.html` 的 61 行，查看原有分页链接。 | 2483 |
| 7 | 2 | `read_file` | 通读 `findOwners.html` 的 35 行，查看表单标签和 `lastName` 参数。 | 1184 |
| 8 | 2 | `read_file` | 通读 `ClinicServiceTests.java` 的 315 行，查看实际仓储查询测试。 | 10303 |
| 9 | 2 | `read_file` | 通读 `OwnerControllerTests.java` 的 318 行，查看原有控制器测试。 | 11978 |
| 10 | 3 | `search_text` | 搜索 `spring-javaformat`，定位 Maven 格式插件配置。 | 135 |
| 11 | 3 | `search_text` | 搜索 `database=`，查数据库配置声明。 | 55 |
| 12 | 3 | `glob` | 匹配 `src/main/resources/application-*`，列出 MySQL 和 PostgreSQL 配置文件。 | 98 |
| 13 | 3 | `search_text` | 搜索 `name=`，查可复用的搜索标签文案。 | 646 |
| 14 | 3 | `search_text` | 搜索 `Franklin`，定位示例主人及相关测试。 | 528 |
| 15 | 3 | `search_text` | 搜索 `VARCHAR`，最多返回 25 条命中，查看数据库字段声明。 | 1397 |
| 16 | 4 | `read_file` | 读取 `pom.xml` 第 194 至 233 行，查看 Java 版本检查、格式校验绑定阶段及 Checkstyle 配置。 | 1472 |
| 17 | 4 | `search_text` | 搜索 `jsoup`，返回 `(no matches)`。 | 12 |
| 18 | 4 | `search_text` | 在 `src/main/resources/db/h2` 搜索 `INSERT INTO owners`，查看默认测试库的主人种子数据。 | 1405 |
| 19 | 4 | `search_text` | 搜索 `th:href`，最多返回 15 条命中，查看 Thymeleaf 模板的链接写法。 | 677 |
| 20 | 5 | `bash` | 尝试把两个定向测试类交给后台 Maven。`run_in_background=true` 先于 `no-prompt` 命中人工审批。本次脚本通过标准输入传给 Python，读取审批答复时输入已结束。历史追踪记录 `waiting → error`、无进程启动；用同样的输入方式离线复现得到 `Error: EOFError: EOF when reading a line`，后台启动调用为 0 次。 | 未进入比对 |
| 21 | 6 | `bash` | 改在前台执行标准定向 Maven 命令，建立修改前基线。23 个文件未通过 `spring-javaformat:validate`，测试未开始。 | 4760 |
| 22 | 7 | `edit_file` | 首次编辑 `OwnerRepository.java`，工具确认文件已更新。这是该文件两次编辑中的第一次。 | 85 |
| 23 | 7 | `edit_file` | 编辑 `findOwners.html`，搜索标签改用已有 `#{name}`，表单继续提交 `lastName`。 | 58 |
| 24 | 8 | `edit_file` | 第二次编辑 `OwnerRepository.java`。两步合计实现全名按序匹配、特殊字符转义和按绑定参数分页查询。 | 85 |
| 25 | 9 | `edit_file` | 首次编辑 `OwnerController.java`，返回文件已更新。 | 85 |
| 26 | 10 | `edit_file` | 第二次编辑 `OwnerController.java`，返回文件已更新。 | 85 |
| 27 | 11 | `edit_file` | 第三次编辑 `OwnerController.java`。三步合计完成搜索词去首尾空白、调用新仓储方法，以及向分页页面和越界跳转传递搜索词。 | 85 |
| 28 | 12 | `bash` | 用 PowerShell 改写 `ownersList.html`，使页码、首页、上一页、下一页和末页链接都携带 `lastName`。 | 24 |
| 29 | 13 | `edit_file` | 首次编辑 `ClinicServiceTests.java`，返回文件已更新。 | 90 |
| 30 | 14 | `edit_file` | 第二次编辑 `ClinicServiceTests.java`，返回文件已更新。 | 90 |
| 31 | 15 | `edit_file` | 第三次编辑 `ClinicServiceTests.java`。这些编辑使查询测试覆盖固定姓名的正反例、特殊字符、空白查询和两页的筛选结果。 | 90 |
| 32 | 16 | `bash` | 用 PowerShell 将同一测试文件里插入主人前后的旧 `Schultz` 查询替换为新方法查询 `Sam Schultz`。 | 24 |
| 33 | 17 | `edit_file` | 首次编辑 `OwnerControllerTests.java`，返回文件已更新。 | 90 |
| 34 | 18 | `edit_file` | 第二次编辑 `OwnerControllerTests.java`，返回文件已更新。 | 90 |
| 35 | 19 | `edit_file` | 第三次编辑 `OwnerControllerTests.java`，返回文件已更新。 | 90 |
| 36 | 20 | `edit_file` | 第四次编辑 `OwnerControllerTests.java`，返回文件已更新。 | 90 |
| 37 | 21 | `edit_file` | 第五次编辑 `OwnerControllerTests.java`，返回文件已更新。 | 90 |
| 38 | 22 | `edit_file` | 第六次编辑 `OwnerControllerTests.java`。六步合计覆盖旧参数、缺省或空白输入、无结果、单条跳详情、越界跳转，以及跟随分页链接后原搜索词仍生效。 | 90 |
| 39 | 23 | `bash` | 加 `-Dspring-javaformat.skip=true` 运行定向测试。43 项通过，Checkstyle 报 0 项违规，构建成功，耗时约 89 秒。 | 3053 |
| 40 | 24 | `bash` | 运行 `git status --short`，再对主人模板和测试目录做 `git diff --stat`、`git diff --check`。该范围检查退出码 0。 | 3394 |
| 41 | 24 | `bash` | 恢复标准 Maven 参数复跑。格式校验失败，此时列出 24 个文件，较基线多了 `OwnerControllerTests.java`。 | 3794 |
| 42 | 25 | `bash` | 用 Maven `help:describe` 查格式插件 `apply` 目标，确认支持 `spring-javaformat.includes` 限定文件。 | 1219 |
| 43 | 26 | `bash` | 执行 `spring-javaformat:apply`，用 `**/OwnerControllerTests.java` 限定范围，命令成功。 | 697 |
| 44 | 27 | `bash` | 再跑标准定向 Maven 命令。仍止于格式校验，违规清单回到开工前的 23 个文件。 | 2101 |
| 45 | 27 | `bash` | 查看主人模板的 `git diff`，再把两个 Java 生产文件纳入 `git diff --check`。检查失败，指出 `OwnerController.java:136` 行尾空白；修改前对应位置也有这行空白。 | 4019 |
| 46 | 28 | `bash` | 再次跳过格式校验运行相同定向测试，43 项全部通过，失败、错误、跳过均为 0，耗时约 19 秒。 | 601 |
