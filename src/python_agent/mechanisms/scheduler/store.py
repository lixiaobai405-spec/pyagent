"""兼容 .scheduled_tasks.json 的持久化；不启动后台线程。"""
import json
import os
import threading
from dataclasses import asdict
from pathlib import Path

from .cron import CronJob, validate_cron


class DurableJobStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> tuple[list[CronJob], list[str]]:
        if not self.path.exists():
            return [], []
        try:
            items = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                raise ValueError("Durable jobs must be a list")
        except (OSError, ValueError) as exc:
            return [], [f"Cannot load durable jobs: {exc}"]
        jobs, errors = [], []
        for item in items:
            try:
                job = CronJob(**item)
                if validate_cron(job.cron):
                    raise ValueError("Invalid cron")
                jobs.append(job)
            except (TypeError, ValueError, AttributeError) as exc:
                errors.append(f"Invalid durable job: {exc}")
        return jobs, errors

    def save(self, jobs):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            temporary.write_text(json.dumps([asdict(j) for j in jobs if j.durable], indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
