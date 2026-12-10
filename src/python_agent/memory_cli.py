"""Local workspace memory commands shared by offline and interactive modes."""

from dataclasses import replace
from difflib import unified_diff
import os
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory, mkdtemp

from .config import ConfigError
from .infrastructure.agent_home import StorageError, WorkspaceStorage
from .infrastructure.console import ConsoleBroker
from .mechanisms.memory import MemoryStore
from .mechanisms.memory.models import MEMORY_ID, MEMORY_STATUSES, MemoryConflictError, MemoryDraft, MemoryRecord
from .mechanisms.trace.privacy import visible_text


MEMORY_QUERY_USAGE = "list [--status active|disabled] | show <记忆ID>"
MEMORY_OFFLINE_USAGE = f"--memory {MEMORY_QUERY_USAGE} | upgrade"
MEMORY_INTERACTIVE_USAGE = (f"/memory {MEMORY_QUERY_USAGE} | add | edit <记忆ID> | "
                            "disable <记忆ID> | restore <记忆ID> | delete <记忆ID>")


def _windows_arguments(command: str) -> list[str]:
    from ctypes import POINTER, byref, c_int, c_void_p, c_wchar_p, windll

    parse = windll.shell32.CommandLineToArgvW
    parse.argtypes = [c_wchar_p, POINTER(c_int)]
    parse.restype = POINTER(c_wchar_p)
    size = c_int()
    arguments = parse(command, byref(size))
    if not arguments:
        raise ValueError("无法解析编辑器命令。")
    try:
        return arguments[:size.value]
    finally:
        free = windll.kernel32.LocalFree
        free.argtypes = [c_void_p]
        free.restype = c_void_p
        free(arguments)


def _open_editor(path: Path) -> None:
    configured = os.environ.get("VISUAL", "").strip() or os.environ.get("EDITOR", "").strip()
    if configured:
        arguments = _windows_arguments(configured) if os.name == "nt" else shlex.split(configured)
    elif os.name == "nt":
        arguments = [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe")]
    else:
        arguments = ["vi"]
    if not arguments or not arguments[0]:
        raise ValueError("编辑器命令为空，请检查 VISUAL 或 EDITOR。")
    try:
        subprocess.run([*arguments, str(path)], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"编辑器启动或运行失败（{type(exc).__name__}），请检查 VISUAL 或 EDITOR。") from None


def _summary(record: MemoryRecord) -> str:
    identity = record.id or f"待分配 ID（{record.filename}）"
    fields = (identity, record.name, record.type, record.status, record.description)
    return " | ".join(" ".join(visible_text(field).splitlines()) for field in fields)


class _MemoryCommands:
    def __init__(self, store: MemoryStore, workspace: Path, console: ConsoleBroker):
        self.store, self.workspace, self.console = store, workspace, console

    def _output(self, message: str) -> None:
        self.console.print(visible_text(message))

    def _confirm(self, action: str) -> bool:
        if self.console.ask(f"{action}？[y/N] ").strip() == "y":
            return True
        self._output("已取消。")
        return False

    def _workspace_preview(self, action: str) -> None:
        self._output(f"{action}预览 | 工作区 {self.workspace}")

    def list_records(self, status: str | None) -> None:
        records = [record for record in self.store.snapshot() if status is None or record.status == status]
        if not records:
            self._output("当前工作区没有符合条件的记忆。")
            return
        self._output(f"记忆 | 工作区 {self.workspace}")
        for record in records:
            self._output(_summary(record))

    def _record(self, identifier: str, *, allow_legacy: bool = False) -> MemoryRecord:
        if allow_legacy and not MEMORY_ID.fullmatch(identifier):
            record = next((record for record in self.store.snapshot()
                           if record.id is None and record.filename == identifier), None)
        else:
            record = self.store.get(identifier)
        if record is None:
            raise ValueError(f"找不到当前工作区的记忆 {identifier}。旧记录可用 --memory upgrade 分配 ID。")
        return record

    def _detail(self, record: MemoryRecord) -> None:
        self._output(_summary(record))
        self._output(f"创建来源 {record.created_via} | 最近更新 {record.updated_via}")
        if record.merged_from:
            self._output("合并来源 " + "、".join(record.merged_from))
        self._output(f"正文\n{record.body}")

    def show(self, identifier: str) -> None:
        self._detail(self._record(identifier, allow_legacy=True))

    def upgrade(self) -> None:
        records = [record for record in self.store.snapshot() if record.id is None]
        if not records:
            self._output("没有待分配 ID 的记忆。")
            return
        self._workspace_preview("分配记忆 ID")
        for record in records:
            self._output(_summary(record))
        if self._confirm("确认分配 ID"):
            upgraded = self.store.upgrade_legacy({record.filename: record.revision for record in records})
            self._output(f"已为 {len(upgraded)} 条记忆分配 ID。")
            for record in upgraded:
                self._output(_summary(record))

    def edit(self, record: MemoryRecord | None = None) -> None:
        previous = record.draft if record else MemoryDraft("", "project", "", "")
        initial = previous.to_document().encode("utf-8")
        with TemporaryDirectory(prefix="pyagent-memory-", ignore_cleanup_errors=True) as directory:
            path = Path(directory) / "memory.md"
            path.write_bytes(initial)
            self._output(f"编辑草稿 {path}\n可修改 name、type、description 和正文。")
            if hasattr(self.console, "open_editor"):
                self.console.open_editor(lambda: _open_editor(path))
            else:
                _open_editor(path)
            saved = path.read_bytes()
            if saved == initial:
                # Some GUI launchers return before their editor window has closed.
                if self.console.ask("保存草稿后按回车预览，输入其他内容取消。 ").strip():
                    self._output("已取消。")
                    return
                saved = path.read_bytes()
            if record is not None and saved == initial:
                self._output("草稿没有变化。")
                return
            try:
                draft = MemoryDraft.from_document(saved.decode("utf-8-sig").replace("\r\n", "\n"))
            except ValueError as exc:
                raise ValueError(f"草稿格式无效，需用 UTF-8 保存 Markdown。{exc}") from None
            previous = replace(previous, body=previous.body.replace("\r\n", "\n"))
            if record is not None and draft == previous:
                self._output("草稿没有变化。")
                return
            self._workspace_preview("编辑记忆" if record else "新增记忆")
            if record is not None:
                self._output(f"当前记录 {_summary(record)}")
                changes = unified_diff(previous.to_document().split("\n"), draft.to_document().split("\n"),
                                       fromfile="当前保存", tofile="拟保存", lineterm="")
                self._output("\n".join(changes))
            else:
                self._output(draft.to_document())
            if not self._confirm("确认保存记忆"):
                return
            if record is None:
                saved_record, created = self.store.create(draft, via="manual")
                self._output(f"{'已新增' if created else '已有相同记忆'} | {_summary(saved_record)}")
                if saved_record.id is None:
                    self._output("使用 --memory upgrade 为该旧记录分配 ID。")
                return
            try:
                saved_record = self.store.update(record.id, draft, expected_revision=record.revision, via="manual")
            except MemoryConflictError:
                recovery = Path(mkdtemp(prefix="pyagent-memory-conflict-")) / path.name
                recovery.write_bytes(saved)
                self._output(f"已保留草稿 {recovery}\n请复制所需内容到重新打开的编辑草稿，预览并确认。")
                raise
            self._output(f"已保存 | {_summary(saved_record)}")

    def change(self, action: str, identifier: str) -> None:
        record = self._record(identifier)
        if action == "edit":
            self.edit(record)
        elif action == "delete":
            self._workspace_preview("永久删除记忆")
            self._output(_summary(record))
            if self._confirm("确认永久删除记忆"):
                self.store.delete(record.id, expected_revision=record.revision)
                self._output(f"已永久删除记忆 {record.id}。")
        else:
            status = "disabled" if action == "disable" else "active"
            saved = self.store.set_status(record.id, status, expected_revision=record.revision)
            self._output(f"{'已停用' if action == 'disable' else '已恢复'} | {_summary(saved)}")

    def conflict(self, conflict: MemoryConflictError) -> None:
        self._output(f"记忆提交冲突，请重新查看并确认。{conflict}")
        if conflict.current is not None:
            self._output("当前已保存的版本")
            self._detail(conflict.current)

    def execute(self, parts: list[str], *, interactive: bool, status: str | None = None) -> None:
        usage = MEMORY_INTERACTIVE_USAGE if interactive else MEMORY_OFFLINE_USAGE
        action, *arguments = parts
        if interactive and action == "list" and len(arguments) == 2 and arguments[0] == "--status":
            status = arguments[1]
            if status not in MEMORY_STATUSES:
                raise ValueError(usage)
            arguments = []
        if status is not None and (action != "list" or arguments):
            raise ValueError("--status 仅用于 --memory list。")
        if action == "list" and not arguments:
            self.list_records(status)
        elif action == "show" and len(arguments) == 1:
            self.show(arguments[0])
        elif not interactive and action == "upgrade" and not arguments:
            self.upgrade()
        elif interactive and action == "add" and not arguments:
            self.edit()
        elif interactive and action in {"edit", "disable", "restore", "delete"} and len(arguments) == 1:
            self.change(action, arguments[0])
        else:
            raise ValueError(usage)


def run_offline_memory(parts: list[str], status: str | None, storage: WorkspaceStorage) -> int:
    store = MemoryStore(storage.workspace / ".memory", storage=storage)
    commands = _MemoryCommands(store, storage.workspace, ConsoleBroker())
    try:
        commands.execute(parts, interactive=False, status=status)
    except MemoryConflictError as exc:
        commands.conflict(exc)
        return 2
    except (EOFError, KeyboardInterrupt):
        commands.console.print("已取消。")
    except (ValueError, OSError) as exc:
        raise ConfigError(visible_text(str(exc))) from None
    return 0


def handle_memory_command(query: str, store: MemoryStore, workspace: Path, console: ConsoleBroker) -> None:
    commands = _MemoryCommands(store, workspace, console)
    try:
        _, *parts = shlex.split(query)
        if not parts:
            console.print(MEMORY_INTERACTIVE_USAGE)
            return
        commands.execute(parts, interactive=True)
    except MemoryConflictError as exc:
        commands.conflict(exc)
    except (EOFError, KeyboardInterrupt):
        console.print("已取消。")
    except (ValueError, OSError, StorageError) as exc:
        console.print(f"记忆操作失败。{visible_text(str(exc))}")
