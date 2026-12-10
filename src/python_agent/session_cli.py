"""Resolve local session commands and prepare managed interactive launches."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit

from .attachment_cli import describe_history_attachments
from .config import ConfigError, Settings
from .infrastructure.agent_home import StorageError, WorkspaceEntry
from .mechanisms.attachment_store import AttachmentStore
from .mechanisms.conversations import ConversationMeta, ConversationStore, ModelIdentity, normalize_conversation_name
from .mechanisms.trace.conversation import SessionTraceHistory
from .mechanisms.trace.privacy import visible_text


COMMANDS = {
    "list": (0, 0, "list"),
    "new": (0, 1, "new [名称]"),
    "continue": (0, 0, "continue"),
    "open": (1, 1, "open <会话ID>"),
    "history": (1, 1, "history <会话ID>"),
    "trace": (1, 3, "trace <会话ID> [编号或轮次ID [步骤]]"),
    "rename-session": (2, 2, "rename-session <会话ID> <名称>"),
    "rename-workspace": (2, 2, "rename-workspace <工作区ID> <名称>"),
}

DEFAULT_BASE_URLS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com/v1",
    "openai_responses": "https://api.openai.com/v1",
}


def model_identity(settings):
    try:
        url = urlsplit(settings.base_url or DEFAULT_BASE_URLS[settings.protocol])
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("invalid model service URL")
        port = url.port
        if port is None:
            port = 443 if url.scheme == "https" else 80
        path = url.path or "/"
        # Anthropic adds its trailing slash after the raw query when one is present.
        if not path.endswith("/") and not (settings.protocol == "anthropic" and url.query):
            path += "/"
        service = (url.scheme, url.hostname.lower(), port, path)
        if url.query:
            service = (*service, url.query)
    except ValueError:
        raise ConfigError("会话需要有效的模型服务地址，请检查 LLM_BASE_URL。") from None
    # A gateway path or query can contain credentials. Only the fingerprint is stored.
    fingerprint = sha256(json.dumps(service).encode("utf-8")).hexdigest()
    return ModelIdentity(settings.protocol, f"sha256:{fingerprint}", settings.model)


@dataclass(frozen=True)
class SessionTarget:
    store: ConversationStore
    workspace: Path
    entry: WorkspaceEntry | None = None
    meta: ConversationMeta | None = None
    name: str | None = None

    def acquire(self, settings, profile_name=None):
        identity = model_identity(settings)
        if self.meta is not None:
            if self.meta.identity != identity:
                raise ConfigError("会话保存时的模型协议、服务或模型与本次配置不一致。请使用原配置或新建会话。")
            return self.store.writer(self.entry.id, self.meta.id)
        entry = self.store.home.register(self.workspace)
        meta = self.store.create(entry.id, self.name, identity, profile_name=profile_name)
        return self.store.writer(entry.id, meta.id)

    def model_alias(self, explicit, env_file):
        if explicit is not None or self.meta is None:
            return explicit
        saved = self.meta.profile_name
        if saved is None:
            try:
                if model_identity(Settings.load(self.workspace, env_file)) == self.meta.identity:
                    return None
            except ConfigError:
                pass

        from .model_profiles import inspect_model_catalog
        try:
            catalog = inspect_model_catalog(self.store.home)
        except ConfigError:
            if saved is None:
                return None
            raise
        if saved is not None:
            issue = next((issue for issue in catalog.issues if issue.alias == saved), None)
            if issue is not None:
                raise ConfigError(issue.message)
        matches = [alias for alias, profile in catalog.profiles.items()
                   if model_identity(profile) == self.meta.identity]
        if saved in matches:
            return saved
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ConfigError(f"多项模型配置匹配该会话，请用 --model 选择：{', '.join(matches)}。")
        if saved is not None:
            raise ConfigError("模型清单中没有与该会话的协议、服务和模型匹配的配置。")
        return None


def _match_workspace(home, explicit, expected):
    if explicit is not None:
        actual = home.lookup(explicit)
        if actual is None or actual.id != expected.id:
            raise ConfigError(f"--workspace 与会话所属工作区不一致：{expected.root}")


def _available(entry):
    try:
        return entry.root.is_dir() and entry.root.resolve() == entry.root
    except (OSError, RuntimeError):
        return False


def _list_workspaces(store, explicit):
    home = store.home
    if explicit is None:
        entries = home.entries()
    else:
        selected = home.lookup(explicit)
        entries = [selected] if selected is not None else []
    if not entries:
        print("没有已登记的工作区。")
    for entry in entries:
        sessions = store.sessions(entry.id)
        unavailable = " [路径不可用]" if not _available(entry) else ""
        print(f"{entry.id} | {entry.name or entry.root.name or entry.root} | {entry.root}{unavailable} | {len(sessions)} 个会话")
        for meta in sessions:
            stamp = meta.updated_at or meta.baseline_at or "尚无完整轮次"
            print(f"  {meta.id} | {meta.name or '未命名会话'} | {stamp}")


def resolve_command(home, args) -> SessionTarget | None:
    action, *values = args.sessions
    command = COMMANDS.get(action)
    if command is None:
        raise ConfigError("用法：--sessions list|new|continue|open|history|trace|rename-session|rename-workspace")
    minimum, maximum, usage = command
    if args.prompt is not None or not minimum <= len(values) <= maximum:
        raise ConfigError(f"用法：--sessions {usage}")

    try:
        return _resolve_command(home, args.workspace, action, values)
    except OSError as exc:
        raise StorageError("无法访问会话数据。请检查用户数据目录及权限。") from exc


def _resolve_command(home, explicit, action, values):
    store = ConversationStore(home)
    if action == "list":
        _list_workspaces(store, explicit)
        return None
    if action == "rename-workspace":
        entry = home.rename(*values)
        print(f"工作区已改名 | {entry.id} | {entry.name}")
        return None
    if action in {"new", "continue"}:
        workspace = explicit if explicit is not None else Path.cwd()
        if not workspace.is_dir():
            raise ConfigError(f"工作目录不存在：{workspace}")
        if action == "new":
            name = normalize_conversation_name(values[0]) if values else None
            return SessionTarget(store, workspace.resolve(), name=name)
        entry = home.lookup(workspace)
        meta = store.latest(entry.id) if entry is not None else None
        if meta is None:
            raise ConfigError("当前工作区没有完整的已保存轮次。请先使用 --sessions new 完成一轮对话。")
    else:
        entry, meta = store.locate(values[0])
        _match_workspace(home, explicit, entry)
        if action == "history":
            attachments = AttachmentStore(store.attachment_directory(entry.id, meta.id))
            baseline = store.baseline(entry.id, meta.id)
            if baseline is not None:
                print(f"重建起点 | {len(baseline.entries)} 条带入问答")
                for number, item in enumerate(baseline.entries, 1):
                    origin = (f"{item.source_session_id} 第 {item.source_number} 轮"
                              if item.source_session_id else f"临时会话第 {item.source_number} 轮")
                    print(f"带入 {number} | {origin}\n用户\n{item.question}\n助手\n{item.answer}\n")
                    if item.attachment_names:
                        print(visible_text("原轮次附件 | " + "、".join(item.attachment_names)))
            rows = store.history(entry.id, meta.id)
            if not rows:
                print("该会话尚无完整轮次。")
            for number, row in enumerate(rows, 1):
                print(f"第 {number} 轮 | {row['time']} | {row['turn_id']}\n用户\n{row['question']}")
                for line in describe_history_attachments(row, attachments):
                    print(line)
                print(f"助手\n{row['answer']}\n")
            return None
        if action == "trace":
            try:
                print(SessionTraceHistory(store, entry, meta.id).query(values[1:]))
            except ValueError as exc:
                raise ConfigError(str(exc)) from None
            return None
        if action == "rename-session":
            renamed = store.rename(entry.id, meta.id, values[1])
            print(f"会话已改名 | {renamed.id} | {renamed.name}")
            return None

    if not _available(entry):
        raise ConfigError(f"会话所属工作区路径不可用：{entry.root}。仍可用 --sessions history 或 --sessions trace 查阅。")
    return SessionTarget(store, entry.root, entry, meta)
