"""仅操作本示例创建的临时 Git 仓库；不会操作当前项目。"""
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.mechanisms.tasks import TaskService, TaskStore
from python_agent.mechanisms.worktrees import WorktreeService


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def main():
    with TemporaryDirectory(prefix="agent-worktrees-") as directory:
        root = Path(directory)
        git(root, "init")
        (root / "input.txt").write_text("offline example", encoding="utf-8")
        git(root, "add", "input.txt")
        git(root, "-c", "user.name=Offline Example", "-c", "user.email=offline@example.invalid", "commit", "-m", "Example baseline")
        tasks = TaskService(TaskStore(root))
        worktrees = WorktreeService(root, tasks)
        task = tasks.create_task("在隔离目录读取输入")
        print(worktrees.create_worktree("reader", task.id))
        print(tasks.claim_task(task.id, "reader"))
        print("任务 cwd：", worktrees.cwd_for_owner("reader"))
        print(tasks.complete_task(task.id, "reader"))
        print("turn 未结束，拒绝移除：", worktrees.remove_worktree("reader"))
        tasks.release_completed_assignment("reader")
        print(worktrees.remove_worktree("reader"))
        print("保留的分支：", git(root, "branch", "--list", "wt/reader"))


if __name__ == "__main__":
    main()
