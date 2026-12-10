"""Opt-in project verification with evidence scoped to this user request."""

from dataclasses import dataclass
from hashlib import file_digest
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import threading
import tomllib
from uuid import uuid4
from xml.etree import ElementTree

from ..config import ConfigError
from ..tools.base import Tool, object_schema
from ..tools.source_paths import is_link


@dataclass(frozen=True)
class Check:
    command: str
    arguments: tuple[str, ...]
    reports: tuple[str, ...]
    required: bool = True
    allow_skipped: bool = False
    inputs: tuple[str, ...] = ()


def _valid_input(path):
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        return False
    relative = PureWindowsPath(path)
    return not relative.anchor and ".." not in relative.parts and bool(relative.parts)


def _load_check(name, config):
    if not isinstance(config, dict) or config.keys() - {
        "command", "arguments", "reports", "required", "allow_skipped", "inputs",
    }:
        raise ValueError(f"Invalid verification check: {name}")
    command = config.get("command")
    args = config.get("arguments", [])
    reports = config.get("reports", [])
    inputs = config.get("inputs", [])
    required, skipped = config.get("required", True), config.get("allow_skipped", False)
    if (not isinstance(command, str) or not command.strip()
            or not isinstance(args, list) or any(not isinstance(arg, str) for arg in args)
            or not isinstance(reports, list) or any(not isinstance(path, str) or not path for path in reports)
            or len(reports) != len(set(reports)) or type(required) is not bool or type(skipped) is not bool
            or not isinstance(inputs, list) or not all(map(_valid_input, inputs))):
        raise ValueError(f"Invalid verification check fields: {name}")
    return Check(command, tuple(args), tuple(reports), required, skipped, tuple(inputs))


def _signature(path):
    try:
        with path.open("rb") as handle:
            info = os.fstat(handle.fileno())
            digest = file_digest(handle, "sha256").hexdigest()
    except FileNotFoundError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino, digest


def _input_snapshot(workspace, scopes):
    snapshot = {}
    root = workspace.root

    def record(path):
        key = path.relative_to(root).as_posix()
        if key in snapshot:
            return
        workspace.resolve(key)
        try:
            info = path.lstat()
        except FileNotFoundError:
            snapshot[key] = "missing"
            return
        if is_link(path, info) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise ValueError(f"Invalid verification input: {key}")
        if stat.S_ISDIR(info.st_mode):
            snapshot[key] = "directory"
            return
        with path.open("rb") as handle:
            snapshot[key] = file_digest(handle, "sha256").hexdigest()

    def unreadable(error):
        raise error

    for scope in scopes:
        path = root / scope
        record(path)
        if snapshot[path.relative_to(root).as_posix()] != "directory":
            continue
        for directory, dirs, files in os.walk(path, onerror=unreadable, followlinks=False):
            base = Path(directory)
            for name in dirs + files:
                record(base / name)
    return snapshot


def _counts(path):
    root = ElementTree.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if not suites:
        raise ValueError("no test suites")
    fields = ("tests", "failures", "errors", "skipped")
    counts = dict.fromkeys(fields, 0)
    for suite in suites:
        values = [int(suite.attrib[key]) for key in fields]
        if min(values) < 0 or sum(values[1:]) > values[0]:
            raise ValueError("invalid test counts")
        for key, value in zip(fields, values):
            counts[key] += value
    reasons = {}
    for suite in suites:
        for node in suite.iterfind("testcase/skipped"):
            message = node.get("message") or node.text or ""
            message = " ".join(message.split())[:300]
            if message and (message in reasons or len(reasons) < 10):
                reasons[message] = reasons.get(message, 0) + 1
    return counts, reasons


class VerificationRun:
    def __init__(self, service, name, check, cwd, reports, inputs):
        self.service, self.name, self.check, self.cwd = service, name, check, cwd
        self.reports = reports
        self.inputs = inputs
        self.id = uuid4().hex

    def mark_unfinished(self):
        self.service.finish(self, {"check": self.name, "run_id": self.id, "status": "failed",
                                   "exit_code": None, "reason": "No process receipt"})

    def finish(self, exit_code, *, task_id=None, artifact=None, process_status=None):
        summaries, skipped_reasons, unavailable = {}, {}, []
        for path, old_signature in self.reports.items():
            try:
                report = self.service.workspace.resolve(path, self.cwd)
                if _signature(report) == old_signature:
                    unavailable.append(path)
                    continue
                summaries[path], reasons = _counts(report)
                if reasons:
                    skipped_reasons[path] = reasons
            except (OSError, ValueError, KeyError, ElementTree.ParseError):
                unavailable.append(path)
        counts = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
        for summary in summaries.values():
            for key, count in summary.items():
                counts[key] += count
        if exit_code != 0 or counts["failures"] or counts["errors"]:
            status = "failed"
        elif unavailable or (self.reports and not counts["tests"]):
            status = "incomplete"
        elif counts["skipped"] and (not self.check.allow_skipped or counts["tests"] == counts["skipped"]):
            status = "skipped"
        else:
            status = "passed"
        receipt = {
            "check": self.name, "run_id": self.id, "status": status, "exit_code": exit_code,
            "cwd": str(self.cwd), "argv": [self.check.command, *self.check.arguments],
            "counts": counts if self.reports else None, "reports": summaries,
            "missing_stale_or_invalid_reports": unavailable,
        }
        if task_id is not None:
            receipt["task_id"] = task_id
        if artifact is not None:
            receipt["artifact"] = artifact
        if process_status is not None:
            receipt["process_status"] = process_status
        if skipped_reasons:
            receipt["skipped_reasons"] = skipped_reasons
        self.service.finish(self, receipt)
        return receipt


class ProjectVerification:
    def __init__(self, workspace, checks):
        self.workspace, self.checks = workspace, checks
        self._lock = threading.Lock()
        self._running = None
        self._receipts = {}
        self._passed_inputs = {}
        self._engaged = False
        self._epoch = 0

    @classmethod
    def load(cls, workspace):
        path = workspace.resolve(".pyagent/verification.toml")
        try:
            with path.open("rb") as handle:
                data = tomllib.load(handle)
            checks = data.get("checks")
            if not isinstance(checks, dict) or not checks:
                raise ValueError("Expected at least one [checks.<name>] entry")
            return cls(workspace, {name: _load_check(name, item) for name, item in checks.items()})
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise ConfigError(f"{path}: {exc}") from exc

    @property
    def has_required_checks(self):
        return any(check.required for check in self.checks.values())

    def begin_query(self, *, required=False):
        with self._lock:
            self._epoch += 1
            self._engaged = required
            self._receipts.clear()
            self._passed_inputs.clear()

    def select(self, name):
        with self._lock:
            if name not in self.checks:
                raise ValueError(f"Unknown verification check: {name}")
            self._engaged = True
            if self._running is None or self._running[0].name != name:
                self._receipts.pop(name, None)
                self._passed_inputs.pop(name, None)
            return self.checks[name]

    def start(self, name, cwd):
        cwd = Path(cwd).resolve()
        check = self.checks[name]
        with self._lock:
            if self._running is not None:
                raise ValueError("A project verification is already running; wait for its result")
            reports = {path: _signature(self.workspace.resolve(path, cwd)) for path in check.reports}
            inputs = _input_snapshot(self.workspace, check.inputs)
            run = VerificationRun(self, name, check, cwd, reports, inputs)
            self._running = (run, self._epoch)
            self._receipts[name] = {"check": name, "status": "running", "run_id": run.id}
        return run

    def finish(self, run, receipt):
        with self._lock:
            if self._running is None or self._running[0] is not run:
                return
            _, epoch = self._running
            self._running = None
            if epoch == self._epoch:
                self._receipts[run.name] = receipt
                if receipt["status"] == "passed" and run.check.inputs:
                    self._passed_inputs[run.name] = run.inputs
                    self._check_inputs(run.name)

    def _check_inputs(self, name):
        expected = self._passed_inputs[name]
        receipt = self._receipts[name]
        try:
            observed = _input_snapshot(self.workspace, self.checks[name].inputs)
        except (OSError, ValueError) as exc:
            receipt.update(status="stale", input_error=type(exc).__name__)
        else:
            if observed == expected:
                return
            changed = sorted(path for path in observed.keys() | expected.keys()
                             if observed.get(path) != expected.get(path))
            receipt.update(status="stale", changed_inputs=changed[:20], changed_input_count=len(changed))
        del self._passed_inputs[name]

    def is_running(self, cwd=None):
        with self._lock:
            return self._running is not None and (cwd is None or self._running[0].cwd == Path(cwd).resolve())

    def status(self):
        with self._lock:
            for name in list(self._passed_inputs):
                self._check_inputs(name)
            return {name: self._receipts.get(name, {"status": "not_run"}) | {"required": check.required}
                    for name, check in self.checks.items()}

    def pending(self, *, refresh=True):
        with self._lock:
            if not self._engaged:
                return {}
            pending = {}
            for name, check in self.checks.items():
                if check.required and refresh and name in self._passed_inputs:
                    self._check_inputs(name)
                status = self._receipts.get(name, {}).get("status", "not_run")
                if check.required and status != "passed":
                    pending[name] = status
            return pending

    def tools(self, *, archive_available=False):
        fields = {"name": {"type": "string", "minLength": 1}, "run_in_background": {"type": "boolean"}}
        if archive_available:
            fields["output_mode"] = {"type": "string", "enum": ["full", "archive"]}
        return [
            Tool("verify_project", ("Run an exact configured project check. Use verification_status for check names "
                                   "and receipts. A standalone shell command cannot replace a required receipt."),
                 object_schema(fields, ["name"]),
                 lambda **_: "Error: Verification must use the session executor.", strict_input=True),
            Tool("verification_status", "Read this request's project check results and required statuses.",
                 object_schema(), lambda: json.dumps(self.status(), ensure_ascii=False)),
        ]
