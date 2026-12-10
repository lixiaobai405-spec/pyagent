# Petclinic 兽医院服务工作台现状

- 类别：功能现状
- 状态：已核实
- 更新日期：2026-12-08

## 当前开发基线

Petclinic 原工作区为 `D:\codex-pj\learn\01-Spring-Petclinic\spring-petclinic`。当前处于 `main`，`HEAD` 为 `3aae6cc`。兽医院功能、迁移脚本和相关测试仍在工作区的未提交改动中。应用使用 Java 17、Spring Boot 4.2.0、Thymeleaf（服务端模板引擎）和 H2 演示数据库。

公开入口沿用主人与宠物档案、就诊历史和兽医目录。主人搜索支持完整姓名的顺序字符匹配，兽医目录支持按专长筛选并保留分页，`/vets/availability` 提供可预约时段。院内从 `/staff` 登录后按角色进入工作入口。[主人搜索](../../../../learn/01-Spring-Petclinic/spring-petclinic/src/main/java/org/springframework/samples/petclinic/owner/OwnerRepository.java#L41) · [员工页面](../../../../learn/01-Spring-Petclinic/spring-petclinic/src/main/resources/templates/staff/index.html)

| 角色 | 已实现的工作内容 | 入口 |
| --- | --- | --- |
| 前台 | 查主人和宠物，创建、改期或取消预约，按医院日期签到，查看候诊队列。重复签到复用同一条就诊记录。 | `/staff`、`/appointments/waiting` |
| 兽医 | 查看分配给自己的门诊，开始接诊，登记主诉、诊断、处理并完成病历。已完成病历锁定。 | `/appointments/consultations` |
| 收费 | 对已完成的门诊预览费用、开账单、确认模拟结算。账单明细保留开单时的项目名称和价格。 | `/appointments/billing` |

预约关联对应的就诊记录，账单关联已完成的就诊。H2、MySQL 和 PostgreSQL 的目录均有结构和迁移脚本。院内权限按前台、指定兽医、收费分配，演示账号使用 `clinic-demo` 配置。[角色配置](../../../../learn/01-Spring-Petclinic/spring-petclinic/docs/clinic-security-v8.md) · [业务与数据库断言](../../../../learn/01-Spring-Petclinic/spring-petclinic/docs/outpatient-acceptance-v9.md)

## 本次复核

- `127.0.0.1:3000` 和 `127.0.0.1:8081` 均拒绝连接。`8080` 上的服务返回 National Instruments 页面。原三终端预览本次未能打开。
- 在 Petclinic 根目录运行下方定向命令。`OutpatientAcceptanceIntegrationTests` 启动 `clinic-demo`，监听本机随机端口，通过实际 HTTP 表单、Cookie 会话和 H2 内存数据库完成预约、签到、接诊、开单、结算与权限断言。结果为 1 项通过、0 失败、0 错误、0 跳过，Maven 退出码 0。测试实例正常关闭。
- 本次复核使用 Java 17 和离线 Maven，按现有验收命令跳过 Java 格式检查。历史九关回归记录为 168 项通过、4 项因 Docker 不可用跳过。MySQL、PostgreSQL 和浏览器视觉效果未在本轮复验。[九关 DeepSeek Flash 回归](2026-12-08-nine-gate-deepseek-replay.md)

```powershell
.\mvnw.cmd -o '-Dspring-javaformat.skip=true' '-Dtest=OutpatientAcceptanceIntegrationTests' test
```
