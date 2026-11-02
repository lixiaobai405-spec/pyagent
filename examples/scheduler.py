"""固定时间触发，展示一次性提示的失败恢复与重启交付。"""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.mechanisms.scheduler import Scheduler


def main():
    with TemporaryDirectory(prefix="agent-cron-") as directory:
        root = Path(directory)
        scheduler = Scheduler(root)
        job = scheduler.schedule_job("* * * * *", "检查测试结果", recurring=False, durable=True)
        scheduler.tick(datetime(2026, 11, 2, 10, 0))
        delivery = scheduler.consume_queue()
        print("首次触发：", [item.prompt for item in delivery])
        scheduler.restore(delivery)  # 模拟模型调用失败。
        print("失败后恢复：", scheduler.has_pending())
        restarted = Scheduler(root)
        replay = restarted.consume_queue()
        print("重启后重投：", [item.id for item in replay])
        restarted.acknowledge(replay)  # 模拟模型调用已接受提示。
        print("确认后删除：", job.id not in Scheduler(root).jobs)
        scheduler.close()
        restarted.close()


if __name__ == "__main__":
    main()
