"""Optional full-screen terminal UI for interactive pyagent sessions."""

from queue import Empty
import sys
from threading import Thread, current_thread

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from .tui_console import TuiChannel, TuiConsole
from .tui_steps import ChatTurn, HistoryViewport, StepData, StepHeading, StepOutput, ToolStep, chat_line, saved_steps
from .agent_home import StorageError
from . import clipboard
from ..attachment_cli import describe_history_attachments
from ..mechanisms.attachments import AttachmentError, load_clipboard_attachment
from ..mechanisms.trace.privacy import visible_text


class RequestScreen(ModalScreen[str]):
    BINDINGS = [("escape", "cancel", "取消"), ("ctrl+c", "cancel", "取消")]

    def __init__(self, request):
        super().__init__()
        self.request = request
        self.reveal = request.private is not None

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            with VerticalScroll(id="request-content"):
                yield Static(Text(self.prompt_text()), id="request-label")
            yield Input(id="request-answer", placeholder=self.answer_hint())

    def on_mount(self):
        self.answer_input = self.query_one(Input)
        self.answer_input.focus()

    def prompt_text(self):
        if self.reveal:
            return "命令含可能的敏感内容。只在此审批窗口显示完整命令？"
        if self.request.kind == "approval":
            return "等待审批\n" + (self.request.private or self.request.label)
        return self.request.label

    def answer_hint(self):
        if self.reveal:
            return "y 查看，Enter 或 Esc 取消"
        if self.request.kind == "approval":
            return "y 允许，a 本会话记住，Enter 或 Esc 拒绝" if self.request.allow_rule else "y 允许，Enter 或 Esc 拒绝"
        return "输入后按 Enter，Esc 取消"

    def finish(self, answer):
        self.query_one("#request-label", Static).update(Text(""))
        self.answer_input.value = ""
        self.dismiss(answer)

    def action_cancel(self):
        self.finish("")

    async def on_input_submitted(self, event: Input.Submitted):
        event.stop()
        if event.input is not self.answer_input:
            return
        answer = event.value.strip()
        if self.request.kind != "approval":
            self.finish(answer)
            return
        answer = answer.casefold()
        if self.reveal and answer in {"y", "yes"}:
            self.reveal = False
            self.query_one("#request-label", Static).update(Text(self.prompt_text(), overflow="fold"))
            await self.answer_input.remove()
            self.answer_input = Input(id="request-confirm", placeholder=self.answer_hint())
            await self.query_one("#dialog", Vertical).mount(self.answer_input)
            self.answer_input.focus()
        elif answer in {"n", "no", ""} or self.reveal:
            self.finish("")
        elif answer in {"y", "yes"} or (answer == "a" and self.request.allow_rule):
            self.finish(answer)


class TerminalApp(App[int]):
    CSS = """
    Screen { layout: vertical; }
    #title, #status { height: 1; background: $panel; padding: 0 1; }
    #chat { height: 1fr; padding: 0 1; }
    #saved, #live { height: auto; }
    .chat-line { height: auto; margin-bottom: 1; }
    ChatTurn, .turn-steps, .turn-reply, ToolStep { height: auto; }
    .step-heading { width: 100%; height: 1; min-height: 1; border: none; text-align: left; }
    .step-output { height: auto; margin: 0 0 0 2; padding-left: 1; border-left: solid $primary; }
    .step-output:focus { border-left: solid $accent; }
    .step-open { height: 1; min-height: 1; border: none; margin-left: 3; }
    .step-position { height: 1; margin: 0 0 1 3; color: $text-muted; }
    #draft { dock: bottom; }
    #draft-attachments { height: auto; max-height: 7; padding: 0 1; }
    #paste-screenshot { height: 1; min-height: 1; border: none; }
    RequestScreen { align: center middle; }
    #dialog { width: 72; max-width: 95%; height: auto; padding: 1;
        border: round $accent; background: $surface; }
    #request-content { height: auto; max-height: 12; }
    """
    BINDINGS = [("f6", "history", "历史"), ("escape", "latest", "最新"),
                ("ctrl+c", "interrupt", "中断"), Binding("ctrl+q", "quit_chat", "退出", priority=True),
                Binding("alt+ctrl+v", "paste_screenshot", "粘贴截图", key_display="Ctrl+Alt+V", priority=True),
                Binding("ctrl+v", "paste_clipboard", show=False, priority=True)]

    def __init__(self, *, clipboard_ctrl_v=False):
        super().__init__()
        self.channel = TuiChannel()
        self._flow = None
        self._controller = None
        self._shown_request = None
        self.current_console = None
        self._failure = None
        self._reply_target = None
        self._turns = {}
        self._history = None
        self._saved_turns = []
        self._dirty_steps = set()
        self._running_steps = set()
        self._status_text = None
        self.clipboard_ctrl_v = clipboard_ctrl_v
        self._attachment_lines = ()

    def new_console(self):
        return TuiConsole(self.channel)

    def compose(self) -> ComposeResult:
        yield Static("pyagent · 聊天", id="title")
        with HistoryViewport(id="chat"):
            yield Vertical(id="saved")
            yield Vertical(id="live")
        yield Static("F6 历史 · Esc 最新 · Ctrl+Q 退出", id="status")
        yield Static("", id="draft-attachments")
        if sys.platform == "win32":
            yield Button("粘贴截图 · Ctrl+Alt+V", id="paste-screenshot")
        yield Input(id="draft", placeholder="输入消息，Enter 发送")

    def on_mount(self):
        self.chat = self.query_one("#chat", VerticalScroll)
        self.draft = self.query_one("#draft", Input)
        self.saved = self.query_one("#saved", Vertical)
        self.live = self.query_one("#live", Vertical)
        self.status_line = self.query_one("#status", Static)
        self.query_one("#draft-attachments", Static).display = False
        self.draft.focus()
        self.set_interval(0.05, self.update_chat)
        self.set_interval(1, self._update_clocks)
        if self._flow is not None:
            self._controller = Thread(target=self._run_flow, name="pyagent-tui-foreground")
            self._controller.start()

    def _run_flow(self):
        self.channel.owner = current_thread()
        try:
            code = self._flow()
        except EOFError:
            code = 0
        except Exception as error:
            self._failure = error
            code = 1
        self.channel.emit(self.channel.console, "exit", code)

    def run_chat(self, active, flow):
        self._flow = flow
        try:
            code = self.run()
        finally:
            self.channel.close()
            if self._controller is None:
                active.close()
            elif self._controller.is_alive():
                session = self.channel.session or active.session
                session.components.shell.close()
                self._controller.join(timeout=2)
                if self._controller.is_alive():
                    print("正在等待当前调用结束并关闭会话。", file=sys.stderr)
                    self._controller.join()
        if self._failure is not None:
            raise self._failure
        return code or 0

    async def _open_session(self, console, session):
        self.current_console = console
        self._reply_target = None
        self._turns.clear()
        self._saved_turns.clear()
        self._dirty_steps.clear()
        self._running_steps.clear()
        self._history = session.session_trace
        await self.saved.remove_children()
        await self.live.remove_children()
        name = (session.conversation.name or "已保存会话") if session.conversation else "临时聊天"
        self.query_one("#title", Static).update(Text(f"pyagent · {name}"))
        if session.baseline is not None:
            for entry in session.baseline.entries:
                source = entry.source_session_id or "临时聊天"
                heading = f"带入问答 · {source}\n你  {entry.question}"
                if entry.attachment_names:
                    heading += "\n原轮次附件 | " + "、".join(entry.attachment_names)
                await self.saved.mount(ChatTurn(heading, entry.answer))
        if self._history is not None and session.conversation.last_turn_id is not None:
            reader = self._history
            last_turn_id = session.conversation.last_turn_id
            self.run_worker(lambda: self._read_history(console, reader, last_turn_id, session.attachment_store),
                            thread=True)
        self.draft.focus()

    def _read_history(self, console, reader, last_turn_id, attachment_store):
        try:
            rows = reader.committed_turns()
            end = next(index for index, row in enumerate(rows, 1) if row["turn_id"] == last_turn_id)
            rows = [{**row, "attachment_lines": describe_history_attachments(row, attachment_store)}
                    for row in rows[:end]]
        except (OSError, StorageError, ValueError, StopIteration):
            rows = None
        self.channel.emit(console, "history", rows)

    def _read_saved_steps(self, console, reader, run_id, *, turn=None, step=None):
        number = step.data.start["step"] if step is not None else None
        try:
            record = reader.read_run(run_id, committed=True, collect=lambda events: saved_steps(
                events, summarize=step is None, only_step=number,
            ))
        except (OSError, StorageError, ValueError):
            record = None
        if step is None:
            self.channel.emit(console, "saved-steps", (turn, record))
        else:
            data = None if record is None else record[0].get(number)
            self.channel.emit(console, "saved-output", (step, data))

    def _load_visible_steps(self):
        region = self.chat.scrollable_content_region
        visible = [turn for turn in self._saved_turns if not turn.history_requested
                   and turn.region.y < region.bottom and turn.region.bottom > region.y]
        for turn in visible[:4]:
            turn.history_requested = True
            console, reader = self.current_console, self._history
            self.run_worker(lambda turn=turn: self._read_saved_steps(console, reader, turn.run_id, turn=turn),
                            thread=True)

    async def _show_saved_steps(self, turn, summary):
        trace = turn.query_one(".turn-steps", Vertical)
        if summary is None:
            await trace.mount(chat_line("无可用追踪"))
            return
        steps, skipped = summary
        console, reader = self.current_console, self._history

        def load_details(step):
            self.run_worker(lambda: self._read_saved_steps(console, reader, turn.run_id, step=step), thread=True)

        for data in steps.values():
            await turn.add_step(data, load_details=load_details)
        if skipped:
            await trace.mount(chat_line(f"已跳过 {skipped} 条损坏或不兼容的追踪记录。"))

    async def _trace_event(self, run_id, event):
        kind = event["event"]
        if kind == "run_start":
            turn = self._reply_target if event["source"] == "user" else None
            if turn is None:
                turn = ChatTurn(f"执行轮次 · {run_id[:8]}", run_id=run_id)
                await self.live.mount(turn)
            turn.run_id = run_id
            self._turns[run_id] = turn
            return
        if "step" not in event or event["step"] is None:
            return
        turn = self._turns.get(run_id)
        if turn is None:
            return
        if kind == "tool_start":
            step = await turn.add_step(StepData(event))
            self._running_steps.add(step)
        elif kind in {"approval", "process_start", "background_start", "tool_output", "output_truncated", "tool_end"}:
            step = turn.steps.get(event["step"])
            if step is not None:
                step.data.apply(event)
                self._dirty_steps.add(step)
                if kind == "tool_end":
                    self._running_steps.discard(step)

    async def _render_event(self, kind, value):
        if kind == "question":
            query, include_attachments = value
            heading = f"你  {query}"
            if include_attachments:
                heading = "\n".join((heading, *self._attachment_lines[1:]))
            self._reply_target = ChatTurn(heading)
            await self.live.mount(self._reply_target)
        elif kind == "text":
            await self.live.mount(chat_line(value))
        elif kind == "result":
            turn, self._reply_target = self._reply_target, None
            text = value.text if value.display_text is None else value.display_text
            if text:
                if turn is None:
                    await self.live.mount(chat_line(text, markdown=bool(value.final_text)))
                else:
                    prefix = text.removesuffix(value.final_text) if value.final_text and text.endswith(value.final_text) else text
                    if prefix.strip():
                        await turn.add_reply(prefix.strip())
                    if value.final_text and text.endswith(value.final_text):
                        await turn.add_reply(value.final_text, markdown=True)
            if value.status not in {"allow", "status", "idle", "cleared"}:
                await self.live.mount(chat_line(f"[{value.status}] {value.reason}"))
        elif kind == "trace":
            await self._trace_event(*value)
        elif kind == "history":
            if value is None:
                await self.saved.mount(chat_line("无法读取已提交的聊天记录。"))
            else:
                self._saved_turns = [ChatTurn("\n".join((f"你  {row['question']}", *row["attachment_lines"])),
                                             row["answer"], run_id=row["turn_id"])
                                     for row in value]
                if self._saved_turns:
                    await self.saved.mount(*self._saved_turns)
        elif kind == "attachments":
            self._attachment_lines = value
            display = self.query_one("#draft-attachments", Static)
            display.update(Text("\n".join(value)))
            display.display = bool(value)
        elif kind == "restore-draft":
            if not self.draft.value:
                self.draft.value = value
                self.draft.cursor_position = len(value)
        elif kind == "saved-steps":
            await self._show_saved_steps(*value)
        elif kind == "saved-output":
            step, data = value
            step.loading = False
            if data is not None:
                step.data = data
                step._rendered_mode = None
            else:
                step.data.unavailable = True
            self._dirty_steps.add(step)

    def _update_clocks(self):
        for step in self._running_steps:
            step.refresh_step()

    def _anchor(self):
        region = self.chat.scrollable_content_region
        for widget in self.chat.query(".step-heading, .chat-line"):
            if widget.region.y < region.bottom and widget.region.bottom > region.y:
                return widget, widget.region.y, self.chat.scroll_y
        return None

    def _restore_anchor(self, anchor):
        widget, y, scroll = anchor
        if widget.is_mounted and self.chat.scroll_y == scroll and widget.region.y != y:
            self.chat.scroll_to(y=scroll + widget.region.y - y, animate=False, immediate=True)

    async def update_chat(self):
        request = self.channel.pending
        if request is not None and request.console is self.current_console:
            self._show_request(request)
        follow = self.chat.scroll_y >= self.chat.max_scroll_y and self.focused is self.draft
        anchor = None if follow or self.channel.events.empty() else self._anchor()
        updated = False
        for _ in range(128):
            try:
                console, kind, value = self.channel.events.get_nowait()
            except Empty:
                break
            if kind == "exit":
                self.exit(value)
                return
            if kind == "session":
                await self._open_session(console, value)
                anchor = None
            elif console is self.current_console:
                await self._render_event(kind, value)
                updated = True
        for step in self._dirty_steps:
            if step.is_mounted:
                step.refresh_step()
        self._dirty_steps.clear()
        if follow and updated:
            self.call_after_refresh(self.chat.scroll_end, animate=False, immediate=True)
        elif updated and anchor is not None:
            self.call_after_refresh(self._restore_anchor, anchor)
        if self._history is not None:
            self._load_visible_steps()
        for step in self.chat.query(ToolStep):
            step.update_position()
        pending = self.channel.pending
        status = "F6 历史 · Esc 最新 · Ctrl+Q 退出"
        if pending is None:
            status = "执行中 · " + status
        if status != self._status_text:
            self.status_line.update(status)
            self._status_text = status

    def _show_request(self, request):
        if request.kind == "chat" or self._shown_request is request:
            return
        self._shown_request = request
        if request.kind == "editor":
            try:
                with self.suspend():
                    request.action()
            except Exception as error:
                self.channel.complete(request, error=ValueError(f"编辑器无法运行（{type(error).__name__}）。"))
            else:
                self.channel.complete(request)
            self._shown_request = None
            return

        def finish(answer):
            self.channel.complete(request, answer)
            self._shown_request = None

        self.push_screen(RequestScreen(request), finish)

    def on_input_submitted(self, event: Input.Submitted):
        request = self.channel.pending
        if (event.input is self.draft and (event.value.strip() or self._attachment_lines) and request is not None
                and request.kind == "chat" and self.channel.complete(request, event.value)):
            event.input.value = ""

    def check_action(self, action, parameters):
        if action == "paste_clipboard" and not self.clipboard_ctrl_v:
            return False
        return super().check_action(action, parameters)

    def _chat_clipboard_request(self):
        request = self.channel.pending
        if (sys.platform == "win32" and request is not None and request.kind == "chat"
                and not isinstance(self.screen, RequestScreen)):
            return request
        return None

    def action_paste_screenshot(self):
        if request := self._chat_clipboard_request():
            self.channel.complete(request, "/attach --clipboard")
            self.draft.focus()

    def action_paste_clipboard(self):
        request = self._chat_clipboard_request()
        if request is None:
            return
        try:
            image = clipboard.read_clipboard_image()
            if image is not None and not isinstance(image, (list, tuple)):
                self.channel.complete(request, load_clipboard_attachment(lambda: image))
            elif text := clipboard.read_clipboard_text():
                self.draft.post_message(events.Paste(text))
            elif isinstance(image, (list, tuple)):
                self.current_console.print("剪贴板中是文件列表。请用 /attach 添加文件路径。")
            else:
                self.current_console.print("剪贴板中没有可粘贴的图片或文本。")
        except (AttachmentError, clipboard.ClipboardError, OSError) as exc:
            self.current_console.print(str(exc) if not isinstance(exc, OSError) else "无法读取剪贴板。")
        self.draft.focus()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "paste-screenshot":
            self.action_paste_screenshot()

    def action_history(self):
        if not self.focus_visible_step():
            self.chat.focus(scroll_visible=False)

    def focus_visible_step(self, *, last=False):
        region = self.chat.scrollable_content_region
        headings = [item for item in self.chat.query(StepHeading) if region.y <= item.region.y < region.bottom]
        if headings:
            headings[-1 if last else 0].focus(scroll_visible=False)
            return True
        return False

    def on_key(self, event: events.Key):
        focused = self.focused
        if event.key in {"left", "right"} and isinstance(focused, (StepHeading, StepOutput)):
            focused.parent.select_mode("full" if event.key == "right" else "folded")
            event.stop()
        elif event.key in {"up", "down", "pageup", "pagedown"} and isinstance(focused, StepHeading):
            headings = list(self.chat.query(StepHeading))
            if event.key in {"up", "down"}:
                index = headings.index(focused) + (-1 if event.key == "up" else 1)
                if 0 <= index < len(headings):
                    headings[index].focus()
            else:
                self.chat.focus(scroll_visible=False)
                if event.key == "pageup":
                    self.chat.scroll_page_up(animate=False)
                else:
                    self.chat.scroll_page_down(animate=False)
            event.stop()

    def on_resize(self):
        if hasattr(self, "chat"):
            self._dirty_steps.update(self.chat.query(ToolStep))

    def action_latest(self):
        self.draft.focus()
        self.chat.scroll_end(animate=False, immediate=True)

    def action_quit_chat(self):
        self.channel.close()
        self.exit(0)

    def action_interrupt(self):
        self.channel.close()
        self.exit(130)
