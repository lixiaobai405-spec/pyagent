"""离线任务板示例；所有文件自动清理。"""
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.mechanisms.tasks import TaskService, TaskStore


def main():
    with TemporaryDirectory(prefix="agent-tasks-") as directory:
        tasks = TaskService(TaskStore(Path(directory)))
        prepare = tasks.create_task("准备输入")
        process = tasks.create_task("处理输入")
        tasks.update_task(process.id, [prepare.id])
        print("依赖未完成：", tasks.claim_task(process.id, "worker"))
        print(tasks.claim_task(prepare.id, "worker"))
        conflict = tasks.claim_task_result(process.id, "worker")
        assert conflict.status == "error" and conflict.current_task_id == prepare.id
        print(conflict.message)
        print(tasks.complete_task(prepare.id, "worker"))
        tasks.release_completed_assignment("worker")
        print("依赖已完成：", tasks.claim_task(process.id, "worker"))
        print(tasks.complete_task(process.id, "worker"))
        print("磁盘重新加载：", TaskService(TaskStore(Path(directory))).load_task(process.id))


if __name__ == "__main__":
    main()
