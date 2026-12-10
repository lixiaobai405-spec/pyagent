"""Disposable prototype for three Windows Terminal interaction checks.

Run: uv run --no-project --with textual==8.2.8 python textual-trace-prototype.py
F8 appends mock output, F9 requests mock approval. No real command runs.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import traceback

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static


class Approval(ModalScreen[bool]):
    BINDINGS = [("escape", "dismiss(False)", "Deny")]

    def compose(self) -> ComposeResult:
        with Vertical(id="approval"):
            yield Static("Simulated approval: Get-ChildItem src/main/java")
            yield Input(placeholder="Allow? [y/N]", id="approval-input")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        answer = event.value.strip().casefold()
        if answer in {"y", "n", ""}:
            self.dismiss(answer == "y")


class TracePrototype(App):
    CSS = """
    Screen { layout: vertical; }
    #banner, #status { height: 1; background: $panel; }
    #chat { height: 1fr; padding: 0 1; }
    #step { width: 100%; height: 1; min-height: 1; border: none; text-align: left; }
    #details { height: auto; margin: 0 0 1 2; padding-left: 1; border-left: solid $primary; }
    #details:focus { border-left: solid $accent; }
    #draft { dock: bottom; }
    Approval { align: center middle; }
    #approval { width: 60; max-width: 95%; height: auto; padding: 1; border: round $warning;
        background: $surface; }
    """
    BINDINGS = [
        ("f6", "focus_step", "History"),
        ("left", "fold", "Fold"),
        ("right", "expand", "Expand"),
        ("escape", "latest", "Latest"),
        ("f8", "append_mock", "Mock output"),
        ("f9", "approve_mock", "Mock approval"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("Textual trace prototype | F6 history  F8 mock output  F9 mock approval  Ctrl+Q quit", id="banner")
        with VerticalScroll(id="chat"):
            yield Static("Earlier chat · Petclinic")
            yield Static("You: List Java source files.")
            yield Button("▸ [06 · bash] list Java files · completed · 80 lines", id="step")
            with VerticalScroll(id="details"):
                yield Static(Text("\n".join(
                    f"{number:02d}  src/main/java/org/springframework/samples/petclinic/Example{number:02d}.java"
                    for number in range(1, 81)
                ), overflow="fold"), id="output")
            yield Static("Agent: PetClinicApplication.java is the entry point.")
            for number in range(1, 28):
                yield Static(f"Later chat · message {number:02d}")
            yield Static("[07 · bash] simulated command running · 0 lines", id="running")
        yield Static("outer 0 | output 0 | mock lines 0", id="status")
        yield Input(placeholder="Chat draft", id="draft")

    def on_mount(self) -> None:
        self.chat = self.query_one("#chat", VerticalScroll)
        self.details = self.query_one("#details", VerticalScroll)
        self.step = self.query_one("#step", Button)
        self.draft = self.query_one("#draft", Input)
        self.mock_lines = 0
        self.answer = None
        self.details.display = False
        self.draft.focus()
        self.set_interval(0.25, self.refresh_status)
        self.call_after_refresh(self.fit_details)

    def on_resize(self) -> None:
        if hasattr(self, "details"):
            self.call_after_refresh(self.fit_details)

    def fit_details(self) -> None:
        self.details.styles.max_height = max(1, min(12, self.chat.content_region.height // 2))

    def refresh_status(self) -> None:
        status = self.query_one("#status", Static)
        status.update(f"outer {self.chat.scroll_y:g} | output {self.details.scroll_y:g}"
                      f" | mock lines {self.mock_lines} | approval {self.answer}")

    def show_details(self, expanded: bool) -> None:
        self.details.display = expanded
        marker = "▾" if expanded else "▸"
        self.step.label = f"{marker} [06 · bash] list Java files · completed · 80 lines"
        if not expanded:
            self.step.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.show_details(not self.details.display)

    def action_focus_step(self) -> None:
        self.step.focus()

    def action_fold(self) -> None:
        if self.focused in (self.step, self.details):
            self.show_details(False)

    def action_expand(self) -> None:
        if self.focused in (self.step, self.details):
            self.show_details(True)

    def action_latest(self) -> None:
        self.draft.focus()
        self.chat.scroll_end(animate=False, immediate=True)

    async def action_append_mock(self) -> None:
        follow = self.chat.scroll_y >= self.chat.max_scroll_y
        self.mock_lines += 1
        self.query_one("#running", Static).update(
            f"[07 · bash] simulated command running · {self.mock_lines} lines"
        )
        await self.chat.mount(Static(f"New mock output {self.mock_lines:02d}"))
        if follow:
            self.call_after_refresh(self.chat.scroll_end, animate=False, immediate=True)

    def action_approve_mock(self) -> None:
        self.push_screen(Approval(), self.record_answer)

    def record_answer(self, allowed: bool) -> None:
        self.answer = allowed


async def verify(pilot, report: Path) -> None:
    app = pilot.app
    result = {
        "windows_terminal_session": bool(os.environ.get("WT_SESSION")),
        "tty": sys.stdin.isatty() and sys.stdout.isatty(),
        "driver": type(app._driver).__name__,
    }

    async def wheel(down: bool) -> None:
        kind = events.MouseScrollDown if down else events.MouseScrollUp
        app.details.post_message(kind(app.details, 1, 1, 0, 0, 0, False, False, False))
        await pilot.pause()

    try:
        assert os.name == "nt" and result["windows_terminal_session"] and result["tty"], result
        assert result["driver"] == "WindowsDriver", result
        await pilot.press("f6", "enter", "tab")
        await pilot.pause()
        assert app.details.display and app.focused is app.details
        height = app.details.size.height
        assert 0 < height <= min(12, app.chat.content_region.height // 2)
        result["viewport"] = {"columns": app.size.width, "rows": app.size.height,
                              "chat_rows": app.chat.content_region.height, "detail_rows": height}

        app.chat.scroll_to(y=1, animate=False, immediate=True)
        await pilot.pause()
        await wheel(True)
        outer_before, inner_before = app.chat.scroll_y, app.details.scroll_y
        content_before = app.chat.max_scroll_y
        assert outer_before == 1 and outer_before < content_before
        assert 0 < inner_before < app.details.max_scroll_y
        await pilot.press("f8")
        await pilot.pause()
        assert app.mock_lines == 1 and app.chat.max_scroll_y > content_before
        assert (app.chat.scroll_y, app.details.scroll_y, app.focused) == (outer_before, inner_before, app.details)
        result["history_anchor"] = {"outer_before": outer_before, "outer_after": app.chat.scroll_y,
                                    "inner_before": inner_before, "inner_after": app.details.scroll_y}

        app.details.scroll_end(animate=False, immediate=True)
        await pilot.pause()
        bottom = app.details.scroll_y
        await wheel(True)
        outer_down = app.chat.scroll_y
        assert app.details.scroll_y == bottom and outer_down > outer_before
        app.details.scroll_home(animate=False, immediate=True)
        await pilot.pause()
        await wheel(False)
        assert app.details.scroll_y == 0 and app.chat.scroll_y < outer_down
        result["wheel_boundaries"] = {"inner_height": height, "inner_bottom": bottom,
                                      "outer_start": outer_before, "outer_after_down": outer_down,
                                      "outer_after_up": app.chat.scroll_y}

        app.draft.value = "unsent chat draft"
        outer_before_approval = app.chat.scroll_y
        await pilot.press("f9")
        assert isinstance(app.screen, Approval) and app.focused.id == "approval-input"
        await pilot.press("down", "y", "enter")
        await pilot.pause()
        assert app.answer is True and app.focused is app.details
        assert app.draft.value == "unsent chat draft" and app.chat.scroll_y == outer_before_approval
        result["approval_focus"] = {"approval": app.answer, "restored_focus": app.focused.id,
                                    "outer_before": outer_before_approval, "outer_after": app.chat.scroll_y,
                                    "draft_preserved": True}
    except Exception:
        result["error"] = traceback.format_exc()
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    app.exit(return_code=int("error" in result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="REPORT", help="Run the three in-app checks in Windows Terminal")
    args = parser.parse_args()
    prototype = TracePrototype()
    if args.verify:
        async def check(pilot):
            await verify(pilot, args.verify)

        prototype.run(auto_pilot=check)
    else:
        prototype.run()
    sys.exit(prototype.return_code or 0)
