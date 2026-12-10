"""独立调度线程与持久交付队列；模型接受后才确认一次性任务。"""
import secrets
import threading
from datetime import datetime
from pathlib import Path

from ...tools.base import Tool, object_schema
from .cron import CronJob, cron_matches, validate_cron
from .store import DurableJobStore


class Scheduler:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.path = self.root / ".scheduled_tasks.json"
        self.store = DurableJobStore(self.path)
        self.jobs: dict[str, CronJob] = {}
        self._queue: list[CronJob] = []
        self._last_fired: dict[str, str] = {}
        self._lock = threading.RLock()
        self._dispatch_paused = False
        self._stop = threading.Event()
        self._thread = None
        self.errors: list[str] = []
        self._load()

    def _load(self):
        jobs, errors = self.store.load()
        self.errors.extend(errors)
        for job in jobs:
            self.jobs[job.id] = job
            if job.pending_delivery:
                self._queue.append(job)

    def _save(self):
        self.store.save(self.jobs.values())

    def schedule_job(self, cron: str, prompt: str, recurring: bool = True, durable: bool = False) -> CronJob:
        error = validate_cron(cron)
        if error:
            raise ValueError(error)
        with self._lock:
            job = CronJob(f"cron_{secrets.token_hex(6)}", cron, prompt, recurring, durable)
            self.jobs[job.id] = job
            try:
                if durable:
                    self._save()
            except Exception:
                self.jobs.pop(job.id)
                raise
            return job

    def cancel_job(self, job_id: str) -> str:
        with self._lock:
            job = self.jobs.pop(job_id, None)
            if not job:
                return f"Job {job_id} not found"
            try:
                if job.durable:
                    self._save()
            except Exception:
                self.jobs[job_id] = job
                raise
            self._queue[:] = [j for j in self._queue if j.id != job_id]
            self._last_fired.pop(job_id, None)
            return f"Cancelled {job_id}"

    def tick(self, now: datetime | None = None):
        now = now or datetime.now()
        marker = now.strftime("%Y-%m-%d %H:%M")
        with self._lock:
            if self._dispatch_paused:
                return
            for job in list(self.jobs.values()):
                if job.pending_delivery or self._last_fired.get(job.id) == marker or not cron_matches(job.cron, now):
                    continue
                if not job.recurring:
                    job.pending_delivery = True
                    try:
                        if job.durable:
                            self._save()
                    except Exception:
                        job.pending_delivery = False
                        raise
                self._queue.append(job)
                self._last_fired[job.id] = marker

    def consume_queue(self) -> list[CronJob]:
        with self._lock:
            jobs, self._queue = self._queue, []
            return jobs

    def acknowledge(self, jobs: list[CronJob]):
        with self._lock:
            removed = {}
            for job in jobs:
                current = self.jobs.get(job.id)
                if current and not current.recurring and current.pending_delivery:
                    removed[job.id] = self.jobs.pop(job.id)
            try:
                if any(job.durable for job in removed.values()):
                    self._save()
            except Exception:
                self.jobs.update(removed)
                raise

    def restore(self, jobs: list[CronJob]):
        with self._lock:
            queued = {job.id for job in self._queue}
            for job in jobs:
                if job.id in self.jobs and job.id not in queued:
                    self._queue.append(self.jobs[job.id])
                    queued.add(job.id)

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._queue)

    def pause_dispatch(self):
        with self._lock:
            self._dispatch_paused = True

    def resume_dispatch(self):
        with self._lock:
            self._dispatch_paused = False

    def transfer_fired_markers(self, successor):
        if self.path != successor.path:
            raise ValueError("定时任务只能交接给同一工作区的新会话。")
        with self._lock:
            markers = {job.id: self._last_fired[job.id] for job in self.jobs.values()
                       if job.durable and job.id in self._last_fired}
        with successor._lock:
            successor._last_fired.update({job_id: marker for job_id, marker in markers.items()
                                         if job_id in successor.jobs and successor.jobs[job_id].durable})

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            thread = threading.Thread(target=self._run, name="agent-cron", daemon=True)
            thread.start()
            self._thread = thread

    def _run(self):
        while not self._stop.wait(1):
            try:
                self.tick()
            except Exception as exc:
                self.errors.append(f"{type(exc).__name__}: {exc}")

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def tools(self):
        string = {"type": "string"}
        def schedule(cron, prompt, recurring=True, durable=False):
            job = self.schedule_job(cron, prompt, recurring, durable)
            return f"Scheduled {job.id}: '{cron}' -> {prompt}"
        def list_jobs():
            with self._lock:
                return "\n".join(f"{j.id}: '{j.cron}' -> {j.prompt}" for j in self.jobs.values()) or "No cron jobs."
        return [
            Tool("schedule_cron", "Schedule a prompt with five-field cron.", object_schema({"cron": string, "prompt": string, "recurring": {"type": "boolean"}, "durable": {"type": "boolean"}}, ["cron", "prompt"]), schedule),
            Tool("list_crons", "List scheduled prompts.", object_schema(), list_jobs),
            Tool("cancel_cron", "Cancel a scheduled prompt.", object_schema({"job_id": string}, ["job_id"]), self.cancel_job),
        ]
