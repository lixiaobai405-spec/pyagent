"""Find repeated work and let explicit or changed-input retries proceed."""

from collections import OrderedDict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from threading import Lock

from ..tools.source_paths import git_files, is_link


_IGNORED_DIRS = {".git", ".pyagent", ".runtime", ".traces", ".task_outputs", ".transcripts", ".usage", ".memory",
                 ".venv", "__pycache__", "node_modules", "target", "build", "dist"}
_TRANSIENT = re.compile(r"temporar|timed?\s*out|network|connection|retry.after|rate.limit|locked|"
                        r"(?:HTTP|status)\s*(?:429|502|503|504)\b", re.IGNORECASE)


def _revision(directory):
    """Collect bounded workspace metadata only after a repeatable process failure."""
    base = Path(directory)
    try:
        names = git_files(base)
        if names is None:
            names = []
            for parent, dirs, files in os.walk(base, followlinks=False):
                path = Path(parent)
                dirs[:] = [name for name in dirs if name not in _IGNORED_DIRS and not is_link(path / name)]
                names.extend((path / name).relative_to(base).as_posix() for name in files)
                if len(names) > 4096:
                    return None
        if len(names) > 4096:
            return None
        fingerprint = sha256(os.environ.get("PATH", "").encode())
        for name in sorted(names):
            path = base / name
            if set(Path(name).parts) & _IGNORED_DIRS:
                continue
            fingerprint.update(os.fsencode(name) + b"\0")
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            fingerprint.update(repr((info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)).encode())
        return fingerprint.digest()
    except (OSError, ValueError):
        return None


def _shell_key(call, cwd):
    data = call.input
    return ("bash", str(cwd), data["command"], tuple(data.get("arguments", ())), "arguments" in data,
            data.get("run_in_background", False), data.get("output_mode", "full"))


def _shell_revision(call, cwd):
    revision = _revision(cwd)
    if revision is None or "arguments" not in call.input:
        return revision
    command = call.input["command"]
    local = Path(cwd) / command
    candidate = local if local.is_file() else shutil.which(command)
    if candidate is None:
        return (revision, None)
    try:
        path = Path(candidate)
        stat = path.stat()
        return revision, str(path.resolve()), stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


class RepeatedTools:
    def __init__(self):
        self._lock = Lock()
        self._epoch = 0
        self._records = OrderedDict()
        self._notices = {}

    @property
    def epoch(self):
        with self._lock:
            return self._epoch

    def begin_query(self):
        with self._lock:
            self._epoch += 1
            self._records.clear()
            self._notices.clear()

    def shell(self, call, cwd, outcome, epoch):
        key = _shell_key(call, cwd)
        if (outcome.status not in {"failed", "start_failed"} or _TRANSIENT.search(outcome.output)
                or (outcome.status == "failed" and outcome.exit_code is None)):
            with self._lock:
                if epoch == self._epoch:
                    self._records.pop(key, None)
            return
        revision = _shell_revision(call, cwd)
        if revision is not None:
            signature = (revision, outcome.status, outcome.exit_code, sha256(outcome.output.encode()).digest())
            self._observe(epoch, key, signature, "Repeated command returned the same failure with no observed "
                          "workspace change. Inspect its evidence or change the command or files before retrying.")

    def repeated_shell(self, call, cwd):
        data = call.input
        if "arguments" not in data or data.get("retry_failed"):
            return None
        key = _shell_key(call, cwd)
        with self._lock:
            prior = self._records.get(key)
        if prior is None or not prior[1]:
            return None
        revision, status, code, _ = prior[0]
        if revision != _shell_revision(call, cwd):
            return None
        return (f"Repeated command skipped: two attempts produced the same {status} result"
                f" (previous exit code: {code}). No new process was started. "
                "Change the inputs or set retry_failed=true to intentionally run it again.")

    def archive(self, call, result, epoch):
        if not isinstance(call.input.get("reference"), str) or result.startswith(
            ("Error: ValueError:", "Error: FileNotFoundError:", "Permission denied")
        ):
            return
        arguments = {"offset": 0} | call.input
        key = ("read_artifact", json.dumps(arguments, sort_keys=True))
        self._observe(epoch, key, sha256(result.encode()).digest(), "The same archive range returned the same text. "
                      "Use a different range or continue with the evidence already read.")

    def _observe(self, epoch, key, signature, notice):
        with self._lock:
            if epoch != self._epoch:
                return
            if (old := self._records.get(key)) is not None and old[0] == signature:
                if not old[1]:
                    self._notices[key] = notice
                warned = True
            else:
                warned = False
            self._records[key] = (signature, warned)
            self._records.move_to_end(key)
            if len(self._records) > 128:
                self._records.popitem(last=False)

    def take_notices(self):
        with self._lock:
            notices = list(dict.fromkeys(self._notices.values()))
            self._notices.clear()
            return notices
