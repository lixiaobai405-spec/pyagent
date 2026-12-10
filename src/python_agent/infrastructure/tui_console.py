"""Thread-safe channel between the interactive controller and Textual."""

from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Lock, current_thread
from typing import Callable


@dataclass(eq=False, repr=False)
class InputRequest:
    console: "TuiConsole"
    kind: str
    label: str = ""
    private: str | None = None
    allow_rule: bool = False
    action: Callable | None = None
    result: Future = field(default_factory=Future)


class TuiChannel:
    def __init__(self):
        self.events = SimpleQueue()
        self.owner = None
        self.session = None
        self.console = None
        self.closed = False
        self.pending = None
        self._lock = Lock()

    def activate(self, session):
        with self._lock:
            if self.closed:
                raise EOFError
            self.session = session
            self.console = session.components.console
            self.emit(self.console, "session", session)

    def emit(self, console, kind, value):
        if not self.closed:
            self.events.put((console, kind, value))

    def is_foreground(self, console):
        return not self.closed and console is self.console and current_thread() is self.owner

    def request(self, request):
        with self._lock:
            if not self.is_foreground(request.console) or self.pending is not None:
                raise EOFError
            self.pending = request
            # An approval is never part of the trace or display event queue.
        return request.result.result()

    def complete(self, request, result=None, *, error=None):
        with self._lock:
            if self.closed or self.pending is not request or request.console is not self.console:
                return False
            self.pending = None
            request.private = None
            if error is None:
                request.result.set_result(result)
            else:
                request.result.set_exception(error)
            return True

    def close(self):
        with self._lock:
            self.closed = True
            if self.session is not None:
                self.session.components.stop_event.set()
            request, self.pending = self.pending, None
            if request is not None:
                request.private = None
                request.result.set_exception(EOFError())


class TuiConsole:
    """Console adapter for one session."""

    def __init__(self, channel):
        self.channel = channel
        self.active = False
        self._submitting = False

    def ask(self, prompt=None):
        kind = "chat" if prompt is None else "input"
        return self.channel.request(InputRequest(self, kind, prompt or ""))

    def choose_number(self, lines, choices):
        self.print("\n".join(lines))
        return self.ask("输入编号后回车，空回车取消 > ").strip()

    def print(self, text):
        self.channel.emit(self, "text", text)

    def print_trace(self, text):
        self.print(text)

    def trace_event(self, run_id, event):
        self.channel.emit(self, "trace", (run_id, event))

    def begin_query(self, query, *, include_attachments=False):
        self.channel.emit(self, "question", (query, include_attachments))

    def show_result(self, result):
        self.channel.emit(self, "result", result)

    def show_attachments(self, lines):
        self.channel.emit(self, "attachments", lines)

    def restore_draft(self, text):
        self.channel.emit(self, "restore-draft", text)

    @contextmanager
    def foreground(self):
        self._submitting = True
        try:
            yield
        finally:
            self._submitting = False

    def can_approve(self, foreground):
        return foreground and self._submitting and self.channel.is_foreground(self)

    def review(self, description, *, sensitive, allow_rule=False):
        request = InputRequest(self, "approval", "" if sensitive else description,
                               description if sensitive else None, allow_rule=allow_rule)
        try:
            return self.channel.request(request)
        except EOFError:
            return ""

    def open_editor(self, action):
        return self.channel.request(InputRequest(self, "editor", action=action))
