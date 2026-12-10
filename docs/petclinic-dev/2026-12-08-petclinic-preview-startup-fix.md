# Petclinic 三终端预览启动修复

- 类别：问题与排查
- 状态：已解决
- 更新日期：2026-12-08

## 原因

旧命令直接复用 Windows 临时目录中的 `java.args`。该文件尚在，记录的 Java 依赖列表缺少扩展工作台所需的 Spring Security。用笔记原命令复现时，Spring Boot 在加载 `ClinicSecurity` 时抛出 `NoClassDefFoundError`，缺失 `UsernameNotFoundException`，因此未监听 `8081`。BrowserSync 独立启动后监听 `3000`，但首页请求无法转发。SCSS 的原 Maven 监听命令可以正常启动。

## 修复与验证

终端 1 改用 `mvnw.cmd spring-boot:run` 随当前 `pom.xml` 解析依赖，仍从源码读取 Thymeleaf 模板和静态文件。终端 2 沿用 LibSass 监听。终端 3 配置保存到 Petclinic 学习笔记目录，按配置文件路径计算工作区，代理 `127.0.0.1:3000` 到 `127.0.0.1:8081`。普通预览用默认配置，工作台账号使用文档所列的 `clinic-demo` 启动配置。[修订后的启动笔记](../../../../learn/01-Spring-Petclinic/notes/2026-12-05-终端启动命令.md#保存后自动刷新页面)

定向检查覆盖 `8081` 直连、`3000` 首页和登录页、匿名员工入口跳转、客户端脚本和 Bootstrap 静态依赖。通过实际 WebSocket 验证 HTML 触发整页刷新，临时 SCSS 经 LibSass 编译后触发 CSS 注入，并通过 `3000` 确认返回包含新样式。验证文件已清理，现有生成 CSS 内容的 SHA-256 相同。之后按用户要求停止三项进程，确认 `3000` 和 `8081` 已释放。

## 手动测试工作台

终端 1 在同一个 PowerShell 会话用 `Read-Host -MaskInput` 设置 `CLINIC_DEMO_DESK_PASSWORD`、`CLINIC_DEMO_VET1_PASSWORD`、`CLINIC_DEMO_VET2_PASSWORD` 和 `CLINIC_DEMO_CASHIER_PASSWORD`，再为三终端启动笔记的 Maven 命令加上 `'-Dspring-boot.run.profiles=clinic-demo'`。另外两终端沿用原命令。从 `http://127.0.0.1:3000/staff` 登录。默认三种角色、四个账号。`desk` 是前台，`vet1`（James Carter）和 `vet2`（Helen Leary）是兽医，`cashier` 是收费。共享登录页和员工首页按角色显示对应功能入口。

手动测试可使用 Maria Escobito 的宠物 Mulligan。`desk` 为 Helen Leary 约医院当天的未来时段并签到，`vet2` 从 My consultations 开始接诊并完成病历，`cashier` 从 Completed consultations for billing 预览费用、创建账单并确认模拟结算。可用 `vet1` 复核同一预约不会出现在另一位兽医的列表。切换账号时先退出，或用不同浏览器会话。[门诊链路验收](../../../../learn/01-Spring-Petclinic/spring-petclinic/docs/outpatient-acceptance-v9.md)

医院时间为 `Asia/Shanghai`，默认 09:00–17:00，最后一个预约从 16:30 开始。晚间进行同日演示时，可在终端 1 的应用参数数组加入 `'--petclinic.availability.closes-at=23:30'`，并选择仍晚于当前时间的时段。该参数只作用于本次启动。手动演示由用户自行启动和操作。
