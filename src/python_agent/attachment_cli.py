"""Attachment commands shared by both interactive terminals."""

from argparse import ArgumentParser
from dataclasses import replace
import re
import shlex
from uuid import uuid4

from .mechanisms.attachments import (
    AttachmentError, AttachmentRef, PreparedAttachment, load_clipboard_attachment,
    load_file_attachment, validate_attachment_limits,
)
from .mechanisms.trace.privacy import visible_text


class _AttachmentParser(ArgumentParser):
    def error(self, _message):
        raise AttachmentError("用法：/attach <路径> [--lines 起-止 | --pages 起-止]，或 /attach --list。")


def _arguments(query):
    parser = _AttachmentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("path", nargs="?")
    actions = parser.add_mutually_exclusive_group()
    for action in ("clipboard", "list", "clear"):
        actions.add_argument(f"--{action}", action="store_true")
    actions.add_argument("--remove", type=int)
    actions.add_argument("--reuse")
    ranges = parser.add_mutually_exclusive_group()
    ranges.add_argument("--lines")
    ranges.add_argument("--pages")
    try:
        tokens = shlex.split(query.split(maxsplit=1)[1], posix=False)
    except (IndexError, ValueError):
        raise AttachmentError("请输入 /attach <路径>，或使用 /attach --list 查看草稿。") from None
    tokens = [part[1:-1] if part.startswith(('"', "'")) and part.endswith(part[0]) else part for part in tokens]
    arguments = parser.parse_args(tokens)
    local_action = (arguments.clipboard or arguments.list or arguments.clear
                    or arguments.remove is not None or arguments.reuse is not None)
    if bool(arguments.path) == bool(local_action) or (local_action and (arguments.lines or arguments.pages)):
        parser.error("")
    return arguments


def _range(value):
    if value is None:
        return None
    if not re.fullmatch(r"[1-9]\d{0,8}-[1-9]\d{0,8}", value):
        raise AttachmentError("请输入从 1 开始的范围，例如 3-5。")
    return tuple(map(int, value.split("-")))


def _description(ref):
    kind = {"image": "图片", "text": "文本", "pdf": "PDF 文本"}[ref.kind]
    selected = ""
    if ref.selected_range:
        first, last = ref.selected_range
        unit = "页" if ref.kind == "pdf" else "行"
        selected = f" · 第 {first}–{last} {unit}"
    return visible_text(f"{ref.name} · {kind} · {ref.size} 字节{selected}")


def describe_history_attachments(row, store):
    return tuple(f"附件 {number} | {_description(ref)}{' · 快照缺失' if not store.available(ref) else ''}"
                 for number, ref in enumerate(map(AttachmentRef.from_dict, row.get("attachments", ())), 1))


class AttachmentDraft:
    def __init__(self):
        self.items = []

    def lines(self, model):
        if not self.items:
            return ()
        return (f"待发送附件 {len(self.items)} 项 · 目标模型 {visible_text(model)}",
                *(f"{i} | {_description(item.ref)}" + (
                    f" · 无可提取文本的页：{', '.join(map(str, item.missing_pages))}" if item.missing_pages else "")
                  for i, item in enumerate(self.items, 1)))

    def announce(self, session, *, explicit=False):
        console = session.components.console
        lines = self.lines(session.components.settings.model)
        update = getattr(console, "show_attachments", None)
        if update is not None:
            update(lines)
        if explicit or (lines and update is None):
            console.print("\n".join(lines) if lines else "没有待发送附件。")

    def add(self, item, session):
        validate_attachment_limits([*self.items, item])
        self.items.append(item)
        self.announce(session)

    def handle(self, query, session):
        args = _arguments(query)
        if args.list:
            self.announce(session, explicit=True)
            return
        if args.clear:
            self.items.clear()
        elif args.remove is not None:
            if not 1 <= args.remove <= len(self.items):
                raise AttachmentError("附件编号超出草稿范围，请先查看 /attach --list。")
            self.items.pop(args.remove - 1)
        else:
            if args.clipboard:
                item = load_clipboard_attachment()
            elif args.reuse is not None:
                item = self._reuse(args.reuse, session)
            else:
                item = load_file_attachment(session.components.workspace, args.path,
                                            lines=_range(args.lines), pages=_range(args.pages))
            self.add(item, session)
            return
        self.announce(session, explicit=not self.items)

    @staticmethod
    def _reuse(value, session):
        if not re.fullmatch(r"[1-9]\d{0,8}:[1-9]\d{0,8}", value):
            raise AttachmentError("请指定轮次和附件编号，例如 /attach --reuse 4:2。")
        turn, number = map(int, value.split(":"))
        rows = session.attachment_history()
        if turn > len(rows) or number > len(rows[turn - 1].get("attachments", ())):
            raise AttachmentError("当前会话没有这个轮次附件。")
        ref = AttachmentRef.from_dict(rows[turn - 1]["attachments"][number - 1])
        contents = session.attachment_store.read(ref)
        return PreparedAttachment(replace(ref, attachment_id=uuid4().hex), contents)


def confirm_missing_for_turn(session):
    missing = session.missing_attachments()
    if not missing:
        return frozenset()
    locations = {
        value["attachment_id"]: f"第 {turn} 轮附件 {number}"
        for turn, row in enumerate(session.attachment_history(), 1)
        for number, value in enumerate(row.get("attachments", ()), 1)
    }
    console = session.components.console
    for ref in missing:
        location = locations.get(ref.attachment_id, "历史附件")
        console.print(visible_text(f"{location} | {ref.name} | 快照缺失"))
    try:
        answer = console.ask("本轮跳过以上缺失附件？[y/N] ")
    except (EOFError, KeyboardInterrupt):
        return None
    if answer.strip().casefold() != "y":
        return None
    return frozenset(ref.attachment_id for ref in missing)
