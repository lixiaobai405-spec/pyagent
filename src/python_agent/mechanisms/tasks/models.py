"""任务文件的稳定数据结构。"""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ClaimResult:
    status: Literal["ok", "error"]
    task_id: str
    message: str
    current_task_id: str | None = None


@dataclass
class Task:
    id: str
    subject: str
    description: str
    status: str
    owner: str | None
    blockedBy: list[str]
    worktree: str | None = None
