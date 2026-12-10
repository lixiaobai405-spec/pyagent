"""Local model selection, preview and managed session creation."""

from contextlib import ExitStack
from dataclasses import dataclass
import re

from .config import ConfigError
from .core.events import HandoffBlocked
from .infrastructure.agent_home import StorageError
from .mechanisms.context.rebuild import ImportedQA, RebuildBaseline
from .mechanisms.conversations import ConversationStore
from .mechanisms.trace.privacy import visible_text
from .model_profiles import PROVIDER_LABELS, inspect_model_catalog
from .session_cli import model_identity


@dataclass
class ActiveSession:
    session: object
    resources: ExitStack
    profile_name: str | None

    def close(self):
        self.resources.close()


def select_questions(entries, selection):
    if not selection or selection.casefold() == "none":
        return ()
    indexes = set()
    for part in selection.split(","):
        match = re.fullmatch(r"([0-9]{1,9})(?:-([0-9]{1,9}))?", part.strip())
        if match is None:
            raise ConfigError("请用轮次编号或范围，例如 1-3,6。")
        start = int(match[1])
        end = int(match[2] or start)
        if not 1 <= start <= end <= len(entries):
            raise ConfigError("所选轮次超出范围。")
        indexes.update(range(start - 1, end))
    return tuple(entries[index] for index in sorted(indexes))


def conversation_questions(store, workspace_id, session_id):
    baseline = store.baseline(workspace_id, session_id)
    saved = tuple(ImportedQA(row["question"], row["answer"], session_id, row["turn_id"], number,
                             _attachment_names(row))
                  for number, row in enumerate(store.history(workspace_id, session_id), 1))
    return baseline.entries if baseline is not None else (), saved


def _attachment_names(row):
    return tuple(item["name"] for item in row.get("attachments", ()))


def _completed_questions(session, storage, store):
    if session.conversation is None:
        return tuple(ImportedQA(row["question"], row["answer"], source_number=number,
                                attachment_names=_attachment_names(row))
                     for number, row in enumerate(session.completed_questions(), 1))
    imported, saved = conversation_questions(store, storage.workspace_entry().id, session.conversation.id)
    return imported + saved


def handoff_effects(session):
    effects = []
    if session.goal.active:
        effects.append("当前 Goal")
    teams = session.components.teams
    if teams.list_teammates() != "No active teammates." and not teams.has_running_work():
        effects.append("空闲队友")
    mcp = session.components.mcp.active_names()
    if mcp:
        effects.append("MCP 连接 " + "、".join(mcp))
    if any(not job.durable for job in session.components.scheduler.jobs.copy().values()):
        effects.append("临时定时任务")
    return effects


def print_rebuild_preview(console, baseline, *, memory_enabled, effects, memory_ids=None):
    console.print(f"带入问答 {len(baseline.entries)} 条")
    for item in baseline.entries:
        source = item.source_session_id or "临时会话"
        turn = f" | {item.source_turn_id}" if item.source_turn_id else ""
        console.print(visible_text(f"{source} 第 {item.source_number} 轮{turn}\n用户\n{item.question}\n助手\n{item.answer}"))
        if item.attachment_names:
            console.print(visible_text("原轮次附件（仅带入问答正文） | " + "、".join(item.attachment_names)))
    console.print(visible_text(f"会话补充说明\n{baseline.note}") if baseline.note else "会话补充说明 | 无")
    console.print(f"工作区记忆 {'启用' if memory_enabled else '关闭'}")
    for memory_id in baseline.excluded_memory_ids:
        status = " | 原记录已不存在" if memory_ids is not None and memory_id not in memory_ids else ""
        console.print(f"记忆排除 | {memory_id}{status}")
    if not baseline.excluded_memory_ids:
        console.print("记忆排除 | 无")
    if effects:
        console.print(visible_text("随当前会话结束：" + "、".join(effects)))


def rebuild_session(session, storage, store, settings, identity, alias, baseline, build_session, *, recheck=None):
    resources = ExitStack()
    handoff = None
    try:
        with session.prepare_handoff() as handoff:
            entry = storage.home.register(storage.workspace)
            writer = resources.enter_context(store.stage_rebuild(entry.id, identity, alias, baseline))
            successor = resources.enter_context(build_session(settings, writer))
            if recheck is not None:
                recheck()
            handoff.finish(successor, publish=writer.publish,
                           publication_completed=lambda: writer.published_meta is not None)
    except BaseException as exc:
        if not (isinstance(exc, KeyboardInterrupt) and handoff is not None and handoff.finished):
            resources.close()
            raise
    successor.conversation = writer.published_meta
    return ActiveSession(successor, resources, alias)


def _select_model(console, current, catalog):
    settings = current.session.components.settings
    console.print(visible_text(f"当前模型 {current.profile_name or '默认配置'} | {settings.model}"))
    choices = {}
    for provider, label in PROVIDER_LABELS.items():
        profiles = [profile for profile in catalog.profiles.values() if profile.provider == provider]
        issues = [issue for issue in catalog.issues if issue.provider == provider]
        if not profiles and not issues:
            continue
        console.print(label)
        for profile in profiles:
            number = str(len(choices) + 1)
            choices[number] = profile
            active = profile.alias == current.profile_name and model_identity(profile) == model_identity(settings)
            marker = " | 当前" if active else ""
            route = "代理" if profile.uses_proxy else "直连"
            console.print(f"  {number} | {profile.alias} | {profile.model} | {route}{marker}")
        for issue in issues:
            console.print(visible_text(f"  配置有误 | {issue.message}"))
    for issue in catalog.issues:
        if issue.provider is None:
            console.print(visible_text(f"配置有误 | {issue.message}"))
    if not choices:
        console.print("没有可切换的模型。")
        return None
    while True:
        answer = console.ask("输入模型编号，回车返回：").strip()
        if not answer:
            return None
        selected = choices.get(answer)
        if selected is not None:
            return selected
        console.print("请输入列表中的编号，或回车返回。")


def _named_profile(catalog, alias):
    profile = catalog.profiles.get(alias)
    if profile is not None:
        return profile
    issue = next((issue for issue in catalog.issues if issue.alias == alias), None)
    raise ConfigError(issue.message if issue is not None else "模型清单中找不到指定简称。")


def handle_model_command(query, current, storage, load_settings, build_session):
    console = current.session.components.console
    parts = query.split()
    try:
        if parts != ["/model"] and (len(parts) != 3 or parts[1] != "use"):
            raise ConfigError("用法：/model 或 /model use <简称>。")
        catalog = inspect_model_catalog(storage.home)
        profile = _select_model(console, current, catalog) if len(parts) == 1 else _named_profile(catalog, parts[2])
        if profile is None:
            return None
        alias = profile.alias
        settings = load_settings(alias)
        identity = model_identity(settings)
        if (identity != model_identity(profile)
                or profile.uses_proxy != (settings.proxy_url is not None)):
            raise ConfigError("模型清单在选择期间已更新，请重新选择。")
        if alias == current.profile_name and settings == current.session.components.settings:
            console.print(f"当前已经使用模型 {alias}。")
            return None
        store = ConversationStore(storage.home)
        entries = _completed_questions(current.session, storage, store)
        if entries:
            for number, item in enumerate(entries, 1):
                first_line = visible_text(item.question).split("\n", 1)[0][:100]
                console.print(f"{number} | {first_line}")
        selection = console.ask("带入问答编号（如 1-3,6，回车跳过）：").strip() if entries else ""
        selected = select_questions(entries, selection)
        source_context = current.session.context_settings
        source_note = source_context.note
        keep_note = source_note and console.ask("带入会话补充说明？[y/N] ").strip().casefold() == "y"
        allow_memory = settings.enable_memory and console.ask("允许新会话使用工作区记忆？[y/N] ").strip().casefold() == "y"
        baseline = RebuildBaseline(selected, source_note if keep_note else None, allow_memory,
                                   source_context.excluded_memory_ids)
        route = "代理" if profile.uses_proxy else "直连"
        console.print(visible_text(f"切换预览 | {alias} | {profile.provider} | {profile.model} | {route}"))
        print_rebuild_preview(console, baseline, memory_enabled=allow_memory, effects=handoff_effects(current.session))
        if console.ask("确认切换？[y/N] ").strip().casefold() != "y":
            console.print("已取消模型切换。")
            return None

        def recheck():
            candidate = inspect_model_catalog(storage.home).profiles.get(alias)
            if (candidate is None or candidate.provider != profile.provider
                    or candidate.uses_proxy != profile.uses_proxy or model_identity(candidate) != identity):
                raise ConfigError("模型清单在选择期间已更新，请重新选择。")

        recheck()
        return rebuild_session(current.session, storage, store, settings, identity, alias, baseline, build_session,
                               recheck=recheck)
    except (EOFError, KeyboardInterrupt):
        console.print("已取消模型切换。")
    except (ConfigError, StorageError, HandoffBlocked) as exc:
        console.print(str(exc))
    except Exception as exc:
        # An SDK or filesystem error may contain connection settings or source text.
        console.print(f"模型切换失败：{type(exc).__name__}。当前会话可继续使用。")
    return None
