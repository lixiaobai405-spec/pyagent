"""Local commands for session context settings and rebuilding."""

import argparse
from dataclasses import replace
import shlex

from .config import ConfigError
from .core.events import HandoffBlocked
from .infrastructure.agent_home import StorageError
from .mechanisms.context.rebuild import RebuildBaseline
from .mechanisms.conversations import ConversationStore
from .mechanisms.memory.models import MEMORY_ID
from .mechanisms.trace.privacy import visible_text
from .model_cli import (conversation_questions, handoff_effects, print_rebuild_preview,
                        rebuild_session, select_questions)


CONTEXT_NOTE_USAGE = "/context set <说明> | /context show | /context clear"
CONTEXT_MEMORY_USAGE = "/context memory list | /context memory exclude <记忆ID> | /context memory restore <记忆ID>"
CONTEXT_REBUILD_USAGE = ("/context rebuild [--keep <轮次范围|none>] [--keep-imported <带入范围>] "
                         "[--without-note] [--exclude-memory <记忆ID>]…")
CONTEXT_INTERACTIVE_ONLY = "/context 是终端交互命令，请先进入终端会话。"


def _note_text(text: str) -> str:
    quoted = text.rstrip()
    if len(quoted) >= 2 and quoted[0] == quoted[-1] and quoted[0] in "\"'":
        return quoted[1:-1]
    return text


def _validate_memory_id(memory_id):
    if not MEMORY_ID.fullmatch(memory_id):
        raise ValueError(f"记忆 ID 格式无效：{memory_id}")


def validate_memory_exclusion(store, memory_id):
    _validate_memory_id(memory_id)
    if store.get(memory_id) is None:
        raise ValueError(f"找不到当前工作区的记忆 {memory_id}。旧记录可用 --memory upgrade 分配 ID。")


def _memory_list(session):
    components = session.components
    records = components.memory_store.snapshot()
    excluded = session.context_settings.excluded_memory_ids
    enabled = components.settings.enable_memory
    components.console.print("当前会话记忆 | 工作区记忆召回" + ("已启用" if enabled else "已关闭"))
    if not records and not excluded:
        components.console.print("当前工作区没有记忆记录，当前会话也没有排除项。")
        return
    excluded_set = set(excluded)
    for record in records:
        statuses = []
        if record.status == "disabled":
            statuses.append("工作区已停用（disabled）")
        if record.id in excluded_set:
            statuses.append("当前会话已排除")
        if not enabled:
            statuses.append("本次运行已关闭召回")
        identity = record.id or f"待分配 ID（{record.filename}）"
        fields = (identity, record.name, record.description, *(statuses or ["可召回（active）"]))
        components.console.print(" | ".join(" ".join(visible_text(field).splitlines()) for field in fields))
    existing_ids = {record.id for record in records}
    merge_results = {source_id: record.id for record in records for source_id in record.merged_from}
    for memory_id in excluded:
        if memory_id not in existing_ids:
            merged = merge_results.get(memory_id)
            result = f" | 已合并至 {merged}" if merged else ""
            components.console.print(f"{memory_id} | 当前会话已排除 | 原记录已不存在{result}")


def _memory_command(session, args):
    components = session.components
    if session.conversation is None:
        raise ValueError("会话记忆排除需要已保存会话。请使用 --sessions new 或 --sessions open。")
    if args == ["list"]:
        _memory_list(session)
        return
    if len(args) != 2 or args[0] not in {"exclude", "restore"}:
        components.console.print(CONTEXT_MEMORY_USAGE)
        return
    action, memory_id = args
    if action == "exclude":
        validate_memory_exclusion(components.memory_store, memory_id)
        session.update_context_settings(
            lambda settings: replace(settings, excluded_memory_ids=(*settings.excluded_memory_ids, memory_id)),
        )
        components.console.print(f"已在当前会话排除记忆 {memory_id}。")
    else:
        _validate_memory_id(memory_id)
        session.update_context_settings(
            lambda settings: replace(settings, excluded_memory_ids=tuple(
                item for item in settings.excluded_memory_ids if item != memory_id
            )),
        )
        components.console.print(f"已移除会话对记忆 {memory_id} 的排除。")


def _rebuild_options(text):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("--keep", action="append", default=[])
    parser.add_argument("--keep-imported", action="append", default=[])
    parser.add_argument("--without-note", action="store_true")
    parser.add_argument("--exclude-memory", action="append", default=[])
    try:
        options, unknown = parser.parse_known_args(shlex.split(text))
    except (argparse.ArgumentError, ValueError) as exc:
        raise ConfigError(f"重建参数无效（{exc}）。\n{CONTEXT_REBUILD_USAGE}") from None
    if unknown:
        raise ConfigError(f"未知重建参数：{' '.join(unknown)}。\n{CONTEXT_REBUILD_USAGE}")
    for flag, values in (("--keep", options.keep), ("--keep-imported", options.keep_imported)):
        if values and (len(values) > 1 or not values[0].strip()):
            raise ConfigError(f"{flag} 需要一份非空的选择范围。\n{CONTEXT_REBUILD_USAGE}")
    if not (options.keep or options.keep_imported):
        raise ConfigError(f"请选择问答范围，空起点使用 --keep none。\n{CONTEXT_REBUILD_USAGE}")
    return options


def _select_range(entries, values, flag):
    try:
        return select_questions(entries, values[0].strip()) if values else ()
    except ConfigError as exc:
        raise ConfigError(f"{flag}：{exc}") from None


def _validate_new_exclusions(memory_store, memory_ids):
    for memory_id in memory_ids:
        try:
            validate_memory_exclusion(memory_store, memory_id)
        except ValueError as exc:
            raise ConfigError(f"--exclude-memory：{exc}") from None


def _existing_exclusions(memory_store, memory_ids):
    if not memory_ids:
        return set()
    return set(memory_ids).intersection(record.id for record in memory_store.snapshot())


def _rebuild(text, current, storage, build_session):
    session = current.session
    source = session.conversation
    if source is None:
        raise ConfigError("上下文重建需要已保存会话。请使用 --sessions new 或 --sessions open。")
    options = _rebuild_options(text)
    components = session.components
    memory_store = components.memory_store
    new_exclusions = tuple(dict.fromkeys(options.exclude_memory))
    _validate_new_exclusions(memory_store, new_exclusions)
    store = ConversationStore(storage.home)
    entry = storage.workspace_entry()
    imported, saved = conversation_questions(store, entry.id, source.id)
    selected = (_select_range(imported, options.keep_imported, "--keep-imported") +
                _select_range(saved, options.keep, "--keep"))
    source_context = session.context_settings
    memory_preference = session.baseline.memory_enabled if session.baseline is not None else None
    baseline = RebuildBaseline(selected, None if options.without_note else source_context.note, memory_preference,
                               (*source_context.excluded_memory_ids, *new_exclusions))
    effects = handoff_effects(session)
    existing_exclusions = _existing_exclusions(memory_store, baseline.excluded_memory_ids)
    console = components.console
    console.print(visible_text(f"重建预览 | 来源会话 {source.id}"))
    print_rebuild_preview(console, baseline, memory_enabled=components.settings.enable_memory,
                          effects=effects, memory_ids=existing_exclusions)
    if console.ask("确认重建并切换？[y/N] ").strip().casefold() != "y":
        console.print("已取消上下文重建。")
        return None

    def recheck():
        if source_context != session.context_settings or effects != handoff_effects(session):
            raise HandoffBlocked("预览后会话设置或交接影响已变化，请重新预览。")
        _validate_new_exclusions(memory_store, new_exclusions)
        if existing_exclusions != _existing_exclusions(memory_store, baseline.excluded_memory_ids):
            raise HandoffBlocked("预览后记忆排除项的记录状态已变化，请重新预览。")

    return rebuild_session(session, storage, store, components.settings, source.identity, current.profile_name,
                           baseline, build_session, recheck=recheck)


def handle_context_command(query, current, storage, build_session):
    session = current.session
    console = session.components.console
    parts = query.split(maxsplit=2)[1:]
    if parts[:1] == ["rebuild"]:
        try:
            return _rebuild(parts[1] if len(parts) == 2 else "", current, storage, build_session)
        except (EOFError, KeyboardInterrupt):
            console.print("已取消上下文重建。")
        except (OSError, ConfigError, StorageError, HandoffBlocked) as exc:
            _print_context_error(console, exc)
        except Exception as exc:
            console.print(f"上下文重建失败：{type(exc).__name__}。当前会话可继续使用。")
        return None
    try:
        if len(parts) == 2 and parts[0] == "set":
            note = _note_text(parts[1])
            if not note.strip():
                raise ValueError("会话补充说明不能为空。可使用 /context clear 清除说明。")
            session.update_context_settings(lambda settings: replace(settings, note=note))
            console.print("已设置会话补充说明。")
        elif parts == ["show"]:
            note = session.context_settings.note
            console.print(f"会话补充说明\n{visible_text(note)}" if note else "尚未设置会话补充说明。")
        elif parts == ["clear"]:
            session.update_context_settings(lambda settings: replace(settings, note=None))
            console.print("已清除会话补充说明。")
        elif parts[:1] == ["memory"]:
            _memory_command(session, parts[1].split() if len(parts) == 2 else [])
        else:
            console.print(f"{CONTEXT_NOTE_USAGE}\n{CONTEXT_MEMORY_USAGE}\n{CONTEXT_REBUILD_USAGE}")
    except (OSError, ValueError, HandoffBlocked) as exc:
        _print_context_error(console, exc)


def _print_context_error(console, exc):
    message = "无法读取或保存会话数据。请检查用户数据目录及权限。" if isinstance(exc, OSError) else str(exc)
    console.print(visible_text(message))
