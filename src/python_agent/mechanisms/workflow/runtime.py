# Adapted from s16_workflow_runtime/code.py; MIT, shareAI Lab.
from __future__ import annotations
import asyncio
import json
import math
import os
import secrets
import threading
from contextlib import contextmanager
from pathlib import Path
from ...infrastructure.locking import lock_file, unlock_file
from .models import WorkflowInputError, Budget, LocalWorkflowTask, serialize_task, validate_run_id
from .registry import WorkflowRegistry, validate_meta, check_permission
from .journal import WorkflowJournal
from .primitives import ExecutionState
from .runner import _unconfigured_runner
from .samples import sample_meta, sample_workflow


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
    os.replace(temporary, path)


class WorkflowRuntime:
    """Explicit run storage, trusted registry and runner ownership."""

    def __init__(self, store: Path, runner_factory=None):
        self.store = Path(store).resolve()
        self.runner_factory = runner_factory or _unconfigured_runner
        self.registry = WorkflowRegistry()
        self.registry.register(sample_meta(), sample_workflow)
        self._run_locks_guard = threading.Lock()
        self._run_locks = {}

    def register(self, meta, script_fn):
        self.registry.register(meta, script_fn)

    def _path(self, filename):
        path = self.store / filename
        if not path.resolve().is_relative_to(self.store):
            raise WorkflowInputError("workflow path escapes the store")
        return path

    def _reserve_run_id(self, meta):
        self.store.mkdir(parents=True, exist_ok=True)
        for _ in range(32):
            run_id = validate_run_id(f"wf_{meta['name']}_{secrets.token_hex(8)}")
            path = self._path(f"{run_id}.json")
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            os.close(fd)
            return run_id
        raise WorkflowInputError("could not allocate a unique workflow runId")

    def _read_snapshot(self, run_id):
        path = self._path(f"{validate_run_id(run_id)}.json")
        if not path.exists():
            raise WorkflowInputError(f"resume snapshot not found for {run_id}")
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise WorkflowInputError(f"invalid resume snapshot for {run_id}") from exc
        if not isinstance(snapshot, dict):
            raise WorkflowInputError(f"invalid resume snapshot for {run_id}")
        return snapshot

    def read_last_run(self):
        path = self._path("last_run.txt")
        return validate_run_id(path.read_text(encoding="utf-8").strip()) if path.exists() else None

    def _save_last_run(self, run_id):
        self._path("last_run.txt").write_text(run_id, encoding="utf-8")

    def tools(self):
        from .tools import workflow_tools
        return workflow_tools(self)

    @contextmanager
    def workflow_run_lock(self, run_id: str):
        """Hold one run across threads and host processes for its full lifecycle."""
        validate_run_id(run_id)
        with self._run_locks_guard:
            local_lock = self._run_locks.setdefault(run_id, threading.Lock())
        if not local_lock.acquire(blocking=False):
            raise WorkflowInputError(f"workflow run {run_id} is already active")

        handle = None
        acquired = False
        try:
            self.store.mkdir(parents=True, exist_ok=True)
            handle = self._path(f"{run_id}.lock").open("a+", encoding="utf-8")
            try:
                lock_file(handle, blocking=False)
                acquired = True
            except BlockingIOError as exc:
                raise WorkflowInputError(
                    f"workflow run {run_id} is already active"
                ) from exc
            yield
        finally:
            if handle is not None:
                try:
                    if acquired:
                        unlock_file(handle)
                finally:
                    handle.close()
            local_lock.release()
            with self._run_locks_guard:
                if not local_lock.locked() and self._run_locks.get(run_id) is local_lock:
                    self._run_locks.pop(run_id, None)

    async def _call_locked(self, meta, script_fn, args, run_id, resuming):
        self._path(f"{run_id}.journal.jsonl")
        if resuming:
            snapshot = self._read_snapshot(run_id)
            if snapshot.get("workflowName") != meta["name"]:
                raise WorkflowInputError("resume runId does not match workflow meta")
            saved_args = snapshot.get("args", {})
            if args is None:
                args = saved_args
            elif args != saved_args:
                raise WorkflowInputError("resume args do not match the original run")
            self._validate_args(args)
            journal = WorkflowJournal(run_id, resume=True, store=self.store)
        else:
            args = args or {}
            journal = WorkflowJournal(run_id, resume=False, store=self.store)
        task_id = f"local_workflow_{run_id}"

        task = LocalWorkflowTask(task_id, run_id, meta)
        # Record the launch envelope before workflow execution starts.
        launched = {"status": "async_launched", "taskId": task_id,
                    "taskType": "local_workflow", "runId": run_id,
                    "workflowName": meta["name"]}
        task.event("async_launched", runId=run_id, taskId=task_id)
        task.event("task_started", workflow=meta["name"],
                   phases=",".join(meta.get("phases", [])) or "-",
                   resume=resuming)
        _write_json(self._path(f"{run_id}.json"), {
            "runId": run_id,
            "workflowName": meta["name"],
            "args": args,
            "task": serialize_task(task),
        })

        try:
            ctx = ExecutionState(
                task, journal, self.runner_factory(), Budget(args.get("budget")), args, self.registry
            )
            result = await script_fn(ctx, args)
            task.status = "completed"
        except Exception as e:                          # failed / stopped close the loop too
            task.status = "failed"
            result = {"error": str(e)}
        finally:
            journal.close()

        _write_json(self._path(f"{run_id}.output.json"), result)
        _write_json(self._path(f"{run_id}.json"), {
            "runId": run_id,
            "workflowName": meta["name"],
            "args": args,
            "task": serialize_task(task),
        })
        self._save_last_run(run_id)
        task.event("task_notification", status=task.status,
                   agents=task.usage["agents"], tokens=task.usage["tokens"],
                   outputFile=str(self._path(f"{run_id}.output.json")))
        return {"launched": launched, "result": result, "task": task}

    @staticmethod
    def _validate_args(args):
        if not isinstance(args, dict):
            raise WorkflowInputError("workflow args must be an object")
        budget = args.get("budget")
        if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget < 0):
            raise WorkflowInputError("budget must be a finite nonnegative number")
        try:
            json.dumps(args, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise WorkflowInputError("workflow args must be JSON serializable") from exc

    async def run_workflow(self, name, args=None, resume_from_run_id=None):
        meta, script_fn = self.registry.resolve(name)
        if args is not None:
            self._validate_args(args)
        check_permission(meta)
        resuming = resume_from_run_id is not None
        run_id = validate_run_id(resume_from_run_id) if resuming else self._reserve_run_id(meta)
        with self.workflow_run_lock(run_id):
            out = await self._call_locked(meta, script_fn, args, run_id, resuming)
        return {"launched": out["launched"], "result": out["result"], "task": serialize_task(out["task"])}

    def run_workflow_sync(self, **tool_input):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            try:
                return json.dumps(asyncio.run(self.run_workflow(**tool_input)), default=str)
            except WorkflowInputError as exc:
                return f"Error: {exc}"
        raise WorkflowInputError("run_workflow_sync cannot run inside an active event loop; await run_workflow instead")
