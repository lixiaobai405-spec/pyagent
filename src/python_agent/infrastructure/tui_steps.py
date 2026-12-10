"""Inline tool steps and the two terminal scroll levels."""

from dataclasses import dataclass, field
from time import monotonic

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.content import Content
from textual.widgets import Button, Static

from .reply_display import ReplyMarkdown
from ..mechanisms.trace.privacy import visible_text
from ..mechanisms.trace.runtime import FAILED, format_round_elapsed, status_label


def chat_line(text, *, markdown=False):
    text = visible_text(text)
    renderable = ReplyMarkdown(text) if markdown else Text(text, overflow="fold")
    return Static(renderable, classes="chat-line")


@dataclass
class StepData:
    start: dict
    latest: dict = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    count: int = 0
    truncated: bool = False
    incomplete: bool = False
    summary_only: bool = False
    unavailable: bool = False
    started: float = field(default_factory=monotonic)

    def apply(self, event):
        kind = event["event"]
        if kind == "tool_end":
            self.latest = event
        elif kind in {"approval", "background_start", "process_start"}:
            if not self.latest or self.latest["event"] != "tool_end":
                self.latest = event
        elif kind == "tool_output":
            text = visible_text(event["text"].rstrip("\n"))
            if text.strip():
                self.lines.append(("[stderr] " if event["stream"] == "stderr" else "") + text)
                if self.summary_only and len(self.lines) > 5:
                    del self.lines[0]
            elif not self.summary_only:
                self.lines.append("")
            self.count += 1
        elif kind == "output_truncated":
            self.truncated = True

    @property
    def status(self):
        kind = self.latest.get("event")
        if kind == "tool_end":
            return self.latest["status"]
        if self.incomplete:
            return "interrupted"
        if kind == "approval" and self.latest["status"] == "waiting":
            return "approval"
        if kind == "background_start":
            return "background"
        return "running"


def saved_steps(events, *, summarize, only_step=None):
    steps, skipped = {}, 0
    for event in events:
        if event is None:
            skipped += 1
            continue
        number = event.get("step")
        if only_step is not None and number != only_step:
            continue
        if event["event"] == "tool_start":
            steps[number] = StepData(event, incomplete=True, summary_only=summarize)
        elif number in steps:
            steps[number].apply(event)
    return steps, skipped


class StepHeading(Button):
    pass


class StepOutput(VerticalScroll):
    pass


class HistoryViewport(VerticalScroll):
    BINDINGS = [("up", "previous_step", "上一步"), ("down", "next_step", "下一步")]

    def action_previous_step(self):
        if not self.app.focus_visible_step(last=True):
            self.scroll_up(animate=False)

    def action_next_step(self):
        if not self.app.focus_visible_step():
            self.scroll_down(animate=False)


class ToolStep(Vertical):
    def __init__(self, data, *, load_details=None):
        super().__init__(classes="tool-step")
        self.data = data
        self.override = None
        self.load_details = load_details
        self.loading = False
        self._rendered_lines = None
        self._rendered_mode = None
        self._rendered_title = None
        self._position = ""

    def compose(self) -> ComposeResult:
        yield StepHeading("", classes="step-heading")
        with StepOutput(classes="step-output"):
            yield Static(Text(""), classes="step-text")
        yield Button("查看已保存输出", classes="step-open")
        yield Static("", classes="step-position")

    def on_mount(self):
        self.heading = self.query_one(StepHeading)
        self.output = self.query_one(StepOutput)
        self.body = self.query_one(".step-text", Static)
        self.open_button = self.query_one(".step-open", Button)
        self.position = self.query_one(".step-position", Static)
        self.refresh_step()

    @property
    def mode(self):
        return self.override or ("preview" if self.data.status in FAILED and self.data.count else "folded")

    def select_mode(self, mode):
        self.override = mode
        if mode == "folded" and self.app.focused is self.output:
            self.heading.focus(scroll_visible=False)
        if mode == "full" and self.data.summary_only and not self.loading and self.load_details:
            self.loading = True
            self.load_details(self)
        self.refresh_step()

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button is self.open_button:
            self.heading.focus(scroll_visible=False)
            self.select_mode("full")
        else:
            self.select_mode("full" if self.mode == "folded" else "folded")

    def update_position(self):
        if self.mode != "full" or not self.is_mounted:
            return
        total = self.output.virtual_size.height
        first = min(total, int(self.output.scroll_y) + 1)
        last = min(total, int(self.output.scroll_y) + self.output.scrollable_content_region.height)
        label = f"屏幕行 {first}–{last} / {total}"
        if label != self._position:
            self.position.update(label)
            self._position = label

    def refresh_step(self):
        data, mode = self.data, self.mode
        status = {"approval": "等待审批", "background": "后台运行中"}.get(data.status, status_label(data.status))
        if data.latest.get("event") == "tool_end":
            status += " · " + format_round_elapsed(data.latest["elapsed"])
            if data.latest.get("exit_code") is not None:
                status += f" · 退出码 {data.latest['exit_code']}"
        elif not data.incomplete and data.status != "approval":
            status += " · " + format_round_elapsed(monotonic() - data.started)
        target = visible_text(data.start["target"]).replace("\n", " ↵ ")
        if len(target) > 120:
            target = target[:119] + "…"
        marker = "▸" if mode == "folded" else "▾"
        title = f"{marker} [{data.start['step']:02d} · {visible_text(data.start['tool'])}] {status} · 输出 {data.count} 行"
        if target:
            title += f" · {target}"
        if title != self._rendered_title:
            self.heading.label = Content(title)
            self._rendered_title = title
        self.output.display = mode != "folded"
        self.output.can_focus = mode == "full"
        self.open_button.display = mode == "preview" and data.count > len(data.lines[-5:])
        self.position.display = mode == "full"
        if mode == "folded":
            self._rendered_mode = mode
            return
        chat = self.app.query_one("#chat", VerticalScroll)
        self.output.styles.max_height = max(1, min(12, chat.content_region.height // 2))
        if mode == "preview":
            lines = [line for line in data.lines if line.strip()][-5:]
        elif data.summary_only:
            lines = ["无可用追踪" if data.unavailable else "正在加载已保存输出…"]
        else:
            lines = list(data.lines) if data.count else ["暂无已保存输出"]
        if data.truncated:
            lines.append("[部分命令输出已省略]")
        if lines != self._rendered_lines or mode != self._rendered_mode:
            first_open = mode == "full" and self._rendered_mode != "full"
            was_at_end = self.output.scroll_y >= self.output.max_scroll_y
            start_at_end = data.status in FAILED or (not data.incomplete and data.latest.get("event") != "tool_end")
            follow = mode == "full" and (start_at_end if first_open else was_at_end)
            self.body.update(Text("\n".join(lines), overflow="fold"))
            if follow and not data.summary_only:
                self.call_after_refresh(self.output.scroll_end, animate=False, immediate=True)
            elif first_open:
                self.output.scroll_home(animate=False, immediate=True)
            self._rendered_lines = lines
            self._rendered_mode = mode


class ChatTurn(Vertical):
    def __init__(self, question, answer=None, *, run_id=None):
        super().__init__(classes="chat-turn")
        self.question = question
        self.answer = answer
        self.run_id = run_id
        self.steps = {}
        self.history_requested = False

    def compose(self) -> ComposeResult:
        yield chat_line(self.question)
        yield Vertical(classes="turn-steps")
        with Vertical(classes="turn-reply"):
            if self.answer:
                yield chat_line(self.answer, markdown=True)

    async def add_step(self, data, *, load_details=None):
        step = ToolStep(data, load_details=load_details)
        self.steps[data.start["step"]] = step
        await self.query_one(".turn-steps", Vertical).mount(step)
        return step

    async def add_reply(self, text, *, markdown=False):
        await self.query_one(".turn-reply", Vertical).mount(chat_line(text, markdown=markdown))
