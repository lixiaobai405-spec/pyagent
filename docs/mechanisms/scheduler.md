# Cron Scheduler：定时提示交付

调度器负责“何时交付提示”，模型调用与历史记录由宿主负责。导入和构造组件不会启动线程；只有 `start()` 会启动可关闭的调度线程。

用户轮次运行期间，到期任务继续排队，轮次结束后由同一主会话的独立事件轮接收。该事件轮沿用主会话的审批模式。已派发后台命令的完成结果可以在用户轮次仍在运行时送回模型。[会话审批](permissions.md)

## 阅读顺序

1. `scheduler/cron.py`：`validate_cron()`、`cron_matches()` 和稳定的 `CronJob` 数据结构。
2. `scheduler/store.py`：`.scheduled_tasks.json` 旧格式的加载与原子替换。
3. `scheduler/service.py`：分钟去重、队列、确认/恢复和线程生命周期。

Cron（定时表达式）采用五字段：分钟、小时、月内日、月份、星期。支持 `*`、`*/n`、数字、范围与逗号列表；星期为 0–6，0 代表周日。月内日和星期都受约束时采用 OR 语义，与旧实现一致。

```python
scheduler = Scheduler(temporary_root)
job = scheduler.schedule_job("*/5 * * * *", "检查任务", recurring=False, durable=True)
scheduler.tick()  # 测试中可传 datetime，避免等待真实时间。
deliveries = scheduler.consume_queue()
try:
    response = model.complete(messages_with(deliveries))
except Exception:
    scheduler.restore(deliveries)
    raise
else:
    scheduler.acknowledge(deliveries)
```

一次性 durable（持久化）任务触发时，先把 `pending_delivery=True` 写入磁盘，再公开队列。宿主成功把提示交给模型后才 `acknowledge()` 删除；失败时 `restore()` 恢复。重启会重新交付尚未确认的一次性任务。这是 at-least-once（至少一次）交付，业务应能容忍在模型已接收但确认尚未落盘时的重复提示。

`schedule_job()` 默认 `durable=False`，会话任务不写入持久文件。旧文件字段 `id/cron/prompt/recurring/durable/pending_delivery` 保持不变；旧文件没有 `pending_delivery` 时默认为 False。定期任务按分钟去重，尚未确认的一次性任务不反复入队。错误记录在实例 `errors` 中。

## 离线学习和验证

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m examples.scheduler
.venv\Scripts\python.exe -m pytest tests/mechanisms/test_scheduler.py -q
```

示例采用固定时间和临时目录，不等待真实时钟，不运行模型，也不需要凭据。
