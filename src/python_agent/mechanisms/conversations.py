"""Committed ordinary conversation state and its independent turn history."""

from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from threading import Lock
from uuid import uuid4

from ..infrastructure.agent_home import AgentHome, StorageError, atomic_json, checked_path
from ..infrastructure.locking import file_lock
from .context.rebuild import ContextSettings, ImportedQA, RebuildBaseline


_ID = re.compile(r"[a-f0-9]{32}")


class ConversationBusy(StorageError):
    """Another process holds this conversation's write lease."""


@dataclass(frozen=True)
class ModelIdentity:
    protocol: str
    service: str
    model: str


@dataclass(frozen=True)
class ConversationMeta:
    id: str
    name: str | None
    identity: ModelIdentity
    created_at: str
    updated_at: str | None = None
    last_turn_id: str | None = None
    history_bytes: int = 0
    profile_name: str | None = None
    baseline_at: str | None = None
    memory_enabled: bool | None = None


@dataclass(frozen=True)
class ConversationSnapshot:
    meta: ConversationMeta
    messages: list[dict]
    baseline: RebuildBaseline | None = None
    context_settings: ContextSettings = ContextSettings()


def _has_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def normalize_conversation_name(name):
    if name is not None and (not isinstance(name, str) or not name.strip() or not name.isprintable()):
        raise StorageError("会话名称必须包含可显示的文字。")
    return name.strip() if name is not None else None


def _now():
    return datetime.now(timezone.utc).isoformat()


def _is_utc(value):
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo == timezone.utc
    except ValueError:
        return False


def _valid_identity(identity):
    return isinstance(identity, ModelIdentity) and all(
        isinstance(value, str) and value for value in (identity.protocol, identity.service, identity.model))


def _valid_profile_name(name):
    return name is None or (isinstance(name, str) and bool(name) and name.isprintable() and name.strip() == name)


def _activity(meta):
    return max((datetime.fromisoformat(stamp) for stamp in (meta.updated_at, meta.baseline_at) if stamp), default=None)


def _valid_messages(messages):
    return isinstance(messages, list) and all(
        isinstance(message, dict) and message.get("role") in ("user", "assistant")
        and isinstance(message.get("content"), (str, list))
        for message in messages)


class _Conversation:
    def __init__(self, root: Path):
        self.root = root

    def path(self, name):
        return checked_path(self.root / name)

    def read_meta(self):
        try:
            payload = json.loads(self.path("meta.json").read_text(encoding="utf-8"))
            version = payload.pop("schema_version")
            if type(version) is not int or version not in (1, 2):
                raise ValueError("invalid schema version")
            identity = ModelIdentity(**payload.pop("identity"))
            meta = ConversationMeta(identity=identity, **payload)
            if (meta.id != self.root.name or not _is_utc(meta.created_at)
                    or not _valid_identity(identity)
                    or not _valid_profile_name(meta.profile_name)
                    or (meta.baseline_at is not None and not _is_utc(meta.baseline_at))
                    or (meta.memory_enabled is not None and (type(meta.memory_enabled) is not bool
                                                             or meta.baseline_at is None))
                    or type(meta.history_bytes) is not int
                    or (meta.last_turn_id is None and (meta.history_bytes != 0 or meta.updated_at is not None))
                    or (meta.last_turn_id is not None and (not _has_id(meta.last_turn_id)
                        or meta.history_bytes <= 0 or not _is_utc(meta.updated_at)))):
                raise ValueError("invalid session metadata")
            normalize_conversation_name(meta.name)
            return meta
        except FileNotFoundError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise StorageError("无法读取会话元数据 meta.json。") from exc

    def publish_meta(self, meta):
        atomic_json(self.path("meta.json"), {"schema_version": 2, **asdict(meta)})

    def publish_baseline(self, baseline):
        atomic_json(self.path("baseline.json"), {"schema_version": 1, **asdict(baseline)})

    def read_baseline(self, memory_enabled):
        try:
            payload = json.loads(self.path("baseline.json").read_text(encoding="utf-8"))
            version = payload.pop("schema_version")
            if type(version) is not int or version != 1 or not isinstance(payload["entries"], list):
                raise ValueError("invalid baseline schema")
            payload["entries"] = tuple(ImportedQA(**entry) for entry in payload["entries"])
            baseline = RebuildBaseline(**payload)
            if baseline.memory_enabled is not memory_enabled:
                raise ValueError("baseline does not match metadata")
            return baseline
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise StorageError("无法读取已保存的会话重建起点 baseline.json。") from exc

    def read_context_settings(self, baseline):
        try:
            payload = json.loads(self.path("context.settings.json").read_text(encoding="utf-8"))
            version = payload.pop("schema_version")
            if type(version) is not int or version != 1 or payload.keys() != {"note", "excluded_memory_ids"}:
                raise ValueError("invalid context settings schema")
            return ContextSettings(**payload)
        except FileNotFoundError:
            return baseline.context_settings if baseline is not None else ContextSettings()
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise StorageError("无法读取会话上下文设置 context.settings.json。") from exc

    def publish_context_settings(self, settings: ContextSettings):
        atomic_json(self.path("context.settings.json"), {"schema_version": 1, **asdict(settings)})

    def matching_context(self, turn_id):
        if turn_id is None:
            return None
        try:
            for name in ("context.json", "context.previous.json"):
                try:
                    payload = json.loads(self.path(name).read_text(encoding="utf-8"))
                except FileNotFoundError:
                    continue
                if (isinstance(payload, dict) and payload.get("turn_id") == turn_id
                        and _valid_messages(payload.get("messages"))):
                    return payload
        except (OSError, ValueError, TypeError) as exc:
            raise StorageError("无法读取已保存的会话上下文。") from exc
        raise StorageError("找不到与会话元数据匹配的上下文。")

    def resume(self):
        with file_lock(self.path("commit.lock")):
            meta = self.read_meta()
            context = self.matching_context(meta.last_turn_id)
            baseline = self.read_baseline(meta.memory_enabled) if meta.baseline_at is not None else None
            if context is not None:
                messages = context["messages"]
            else:
                messages = baseline.messages() if baseline is not None else []
            return ConversationSnapshot(meta, messages, baseline, self.read_context_settings(baseline))

    def history(self):
        with file_lock(self.path("commit.lock"), create=False):
            meta = self.read_meta()
        if not meta.history_bytes:
            return []
        # A later commit may change the tail, but it never rewrites this committed prefix.
        try:
            rows, remaining = [], meta.history_bytes
            with self.path("history.jsonl").open("rb") as handle:
                while remaining:
                    line = handle.readline(remaining)
                    if not line.endswith(b"\n"):
                        raise ValueError("incomplete history")
                    remaining -= len(line)
                    row = json.loads(line)
                    if (not isinstance(row, dict) or not _has_id(row.get("turn_id")) or not _is_utc(row.get("time"))
                            or not isinstance(row.get("question"), str) or not isinstance(row.get("answer"), str)):
                        raise ValueError("invalid history row")
                    rows.append(row)
            if rows[-1]["turn_id"] != meta.last_turn_id or rows[-1]["time"] != meta.updated_at:
                raise ValueError("history does not match metadata")
            return rows
        except (OSError, ValueError) as exc:
            raise StorageError("无法读取已提交的会话历史 history.jsonl。") from exc

    def append_history(self, offset, row):
        encoded = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
        with self.path("history.jsonl").open("a+b") as handle:
            if handle.tell() < offset:
                raise StorageError("会话历史短于已提交位置，无法保存。")
            handle.truncate(offset)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        return offset + len(encoded)


class _ConversationWriter:
    def __init__(self, conversation: _Conversation, workspace_id: str):
        self._conversation = conversation
        self.workspace_id = workspace_id
        self._active = True
        self._lifetime_lock = Lock()

    def _deactivate(self):
        # Release the file lease only after the current storage operation has finished.
        with self._lifetime_lock:
            self._active = False

    def _require_writable(self):
        if not self._active:
            raise StorageError("会话写锁已释放。")

    def resume(self):
        return self._conversation.resume()

    @property
    def attachment_directory(self):
        return self._conversation.root / "attachments"

    def has_committed(self, turn_id):
        return self._conversation.read_meta().last_turn_id == turn_id

    def history(self):
        return self._conversation.history()

    def publish_meta(self, meta):
        self._conversation.publish_meta(meta)

    def save_context_settings(self, settings: ContextSettings) -> None:
        with self._lifetime_lock:
            self._require_writable()
            if not isinstance(settings, ContextSettings):
                raise StorageError("会话上下文设置格式无效。")
            conversation = self._conversation
            try:
                with file_lock(conversation.path("commit.lock")):
                    conversation.publish_context_settings(settings)
            except StorageError:
                raise
            except (OSError, ValueError) as exc:
                raise StorageError("无法保存会话上下文设置。请检查用户数据目录及权限。") from exc

    def save_compacted_context(self, messages):
        with self._lifetime_lock:
            self._require_writable()
            if not _valid_messages(messages):
                raise StorageError("压缩后的会话上下文格式无效。")
            conversation = self._conversation
            with file_lock(conversation.path("commit.lock")):
                turn_id = conversation.read_meta().last_turn_id
                if turn_id is not None:
                    atomic_json(conversation.path("context.json"), {"turn_id": turn_id, "messages": messages})

    def save_turn(self, *, turn_id, question, answer, messages, attachments=()):
        with self._lifetime_lock:
            self._require_writable()
            if not _has_id(turn_id):
                raise StorageError("轮次 ID 格式无效。")
            if not isinstance(question, str) or not isinstance(answer, str) or not _valid_messages(messages):
                raise StorageError("会话轮次内容格式无效。")
            conversation = self._conversation
            with file_lock(conversation.path("commit.lock")):
                old = conversation.read_meta()
                if old.last_turn_id == turn_id:
                    return
                previous = conversation.matching_context(old.last_turn_id)
                if previous is not None:
                    atomic_json(conversation.path("context.previous.json"), previous)
                atomic_json(conversation.path("context.json"), {"turn_id": turn_id, "messages": messages})
                now = _now()
                row = {
                    "turn_id": turn_id, "time": now, "question": question, "answer": answer,
                }
                if attachments:
                    row["attachments"] = [ref.to_dict() for ref in attachments]
                end = conversation.append_history(old.history_bytes, row)
                # The old snapshot and committed history byte range remain readable until this replace.
                self.publish_meta(replace(old, last_turn_id=turn_id, history_bytes=end, updated_at=now))


class _StagedConversationWriter(_ConversationWriter):
    def __init__(self, conversation, workspace_id, prepared_meta):
        super().__init__(conversation, workspace_id)
        self._prepared_meta = prepared_meta
        self.published_meta = None

    def resume(self):
        meta = self._prepared_meta
        if meta is None:
            return super().resume()
        if not self._active:
            raise StorageError("会话写锁已释放。")
        baseline = self._conversation.read_baseline(meta.memory_enabled)
        return ConversationSnapshot(meta, baseline.messages(), baseline, baseline.context_settings)

    def publish(self):
        with self._lifetime_lock:
            super()._require_writable()
            if self._prepared_meta is None:
                return self._conversation.read_meta()
            meta = replace(self._prepared_meta, baseline_at=_now())
            try:
                self.publish_meta(meta)
                self.published_meta = meta
            except (KeyboardInterrupt, OSError, ValueError) as exc:
                # The atomic replace may have completed just before interruption.
                with suppress(FileNotFoundError, StorageError):
                    if self._conversation.read_meta() == meta:
                        self.published_meta = meta
                        self._prepared_meta = None
                        return meta
                if isinstance(exc, KeyboardInterrupt):
                    raise
                raise StorageError("无法发布重建会话。请检查用户数据目录及权限。") from exc
            self._prepared_meta = None
            return meta

    def _require_writable(self):
        super()._require_writable()
        if self._prepared_meta is not None:
            raise StorageError("请先发布重建会话。")


class ConversationStore:
    def __init__(self, home: AgentHome):
        self.home = home

    def _root(self, workspace_id):
        entry = self.home.by_id(workspace_id)
        if entry is None:
            raise StorageError("找不到该工作区。")
        return checked_path(self.home.directory(entry) / "sessions", directory=True)

    def _existing(self, workspace_id, session_id):
        if not _has_id(session_id):
            raise StorageError("会话 ID 格式无效。")
        conversation = _Conversation(checked_path(self._root(workspace_id) / session_id, directory=True))
        if not conversation.path("meta.json").is_file():
            raise StorageError("找不到该会话。")
        return conversation

    def _new_meta(self, name, identity, profile_name):
        if not _valid_identity(identity):
            raise StorageError("会话模型标识无效。")
        if not _valid_profile_name(profile_name):
            raise StorageError("会话模型简称无效。")
        return ConversationMeta(uuid4().hex, normalize_conversation_name(name), identity, _now(),
                                profile_name=profile_name)

    def create(self, workspace_id, name, identity, profile_name=None):
        meta = self._new_meta(name, identity, profile_name)
        root = checked_path(self._root(workspace_id) / meta.id, directory=True)
        try:
            root.mkdir(parents=True, exist_ok=False)
            _Conversation(root).publish_meta(meta)
        except OSError as exc:
            raise StorageError("无法建立会话。请检查用户数据目录及权限。") from exc
        return meta

    def sessions(self, workspace_id):
        try:
            records = []
            for directory in self._root(workspace_id).iterdir():
                if _has_id(directory.name):
                    try:
                        records.append(_Conversation(checked_path(directory, directory=True)).read_meta())
                    except FileNotFoundError:
                        # Creation is visible when it publishes the first metadata file.
                        continue
            return sorted(records, key=lambda meta: (_activity(meta) or datetime.fromisoformat(meta.created_at),
                                                     meta.id), reverse=True)
        except FileNotFoundError:
            return []

    def locate(self, session_id):
        if not _has_id(session_id):
            raise StorageError("会话 ID 格式无效。")
        for entry in self.home.entries():
            root = checked_path(self.home.directory(entry) / "sessions" / session_id, directory=True)
            try:
                return entry, _Conversation(root).read_meta()
            except FileNotFoundError:
                continue
        raise StorageError("找不到该会话。")

    def latest(self, workspace_id):
        return next((meta for meta in self.sessions(workspace_id)
                     if meta.updated_at is not None or meta.baseline_at is not None), None)

    def rename(self, workspace_id, session_id, name):
        name = normalize_conversation_name(name)
        conversation = self._existing(workspace_id, session_id)
        with file_lock(conversation.path("commit.lock")):
            meta = replace(conversation.read_meta(), name=name)
            conversation.publish_meta(meta)
            return meta

    @contextmanager
    def _writer_lease(self, conversation):
        with ExitStack() as stack:
            try:
                stack.enter_context(file_lock(conversation.path("writer.lock"), blocking=False))
            except BlockingIOError as exc:
                raise ConversationBusy("该会话正由另一个终端使用。可以查看历史或打开其他会话。") from exc
            except OSError as exc:
                raise StorageError("无法获取会话写锁。请检查用户数据目录及权限。") from exc
            yield

    @contextmanager
    def writer(self, workspace_id, session_id):
        conversation = self._existing(workspace_id, session_id)
        with self._writer_lease(conversation):
            writer = _ConversationWriter(conversation, workspace_id)
            try:
                yield writer
            finally:
                writer._deactivate()

    @contextmanager
    def stage_rebuild(self, workspace_id, identity, profile_name, baseline):
        """Hold the new conversation's write lease while its session is initialized and published."""
        if not isinstance(baseline, RebuildBaseline):
            raise StorageError("会话重建起点格式无效。")
        meta = replace(self._new_meta(None, identity, profile_name), memory_enabled=baseline.memory_enabled)
        conversation = _Conversation(checked_path(self._root(workspace_id) / meta.id, directory=True))
        try:
            conversation.root.mkdir(parents=True, exist_ok=False)
        except OSError as exc:
            raise StorageError("无法建立重建会话。请检查用户数据目录及权限。") from exc
        try:
            with self._writer_lease(conversation):
                try:
                    conversation.publish_baseline(baseline)
                except (OSError, ValueError) as exc:
                    raise StorageError("无法保存会话重建起点。请检查用户数据目录及权限。") from exc
                writer = _StagedConversationWriter(conversation, workspace_id, meta)
                try:
                    yield writer
                finally:
                    writer._deactivate()
        finally:
            # Roll back unpublished files after releasing the lock, which is required on Windows.
            with suppress(OSError, StorageError):
                if not conversation.path("meta.json").exists():
                    for name in ("baseline.json", "writer.lock"):
                        conversation.path(name).unlink(missing_ok=True)
                    conversation.root.rmdir()

    def baseline(self, workspace_id, session_id):
        conversation = self._existing(workspace_id, session_id)
        meta = conversation.read_meta()
        return conversation.read_baseline(meta.memory_enabled) if meta.baseline_at is not None else None

    def resume(self, workspace_id, session_id):
        return self._existing(workspace_id, session_id).resume()

    def history(self, workspace_id, session_id):
        return self._existing(workspace_id, session_id).history()

    def attachment_directory(self, workspace_id, session_id):
        return self._existing(workspace_id, session_id).root / "attachments"
