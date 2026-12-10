"""协调终端输入；后台线程只能输出，不能抢占交互审批。"""

from contextlib import contextmanager
import os
import sys
import threading


@contextmanager
def _menu_key_reader():
    if os.name == "nt":
        from msvcrt import getwch

        def read():
            key = getwch()
            if key in {"\x00", "\xe0"}:
                getwch()
                return None
            return key

        yield read
        return

    import termios
    import tty

    fd = sys.stdin.fileno()
    attributes = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        yield lambda: os.read(fd, 1).decode("latin1")
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, attributes)


class ConsoleBroker:
    def __init__(self, reader=None):
        self.reader = reader
        self.active = False
        self.prompt = "python-agent >> "
        self._input_lock = threading.Lock()
        self._trace_lock = threading.Lock()
        self._approving = False
        self._reading_prompt = False
        self._menu_open = False
        self._deferred_trace = []

    @contextmanager
    def _input(self, prompt, *, menu=False):
        with self._input_lock:
            with self._trace_lock:
                self._approving = prompt is not None
                self._reading_prompt = prompt is None
                self._menu_open = menu
            try:
                yield
            finally:
                with self._trace_lock:
                    self._approving = self._reading_prompt = self._menu_open = False
                    for message in self._deferred_trace:
                        try:
                            print(message, file=sys.stderr, flush=True)
                        except (OSError, UnicodeError, ValueError):
                            break
                    self._deferred_trace.clear()

    def ask(self, prompt: str | None = None) -> str:
        with self._input(prompt):
            return (self.reader or input)(self.prompt if prompt is None else prompt)

    def choose_number(self, lines, choices):
        from rich.console import Console

        screen = Console()
        if self.reader is not None or not self.can_reveal() or not screen.is_terminal or screen.is_dumb_terminal:
            self.print("\n".join(lines))
            return self.ask("输入编号后回车，空回车取消 > ").strip()

        from rich.live import Live
        from rich.panel import Panel
        from rich.text import Text

        def panel(choice=""):
            prompt = f"输入编号后回车，空回车取消 > {choice}"
            return Panel(Text("\n".join([*lines, "", prompt])),
                         title="审批方式", title_align="left", expand=False)

        with self._input("", menu=True), _menu_key_reader() as read:
            with Live(panel(), console=screen, auto_refresh=False, transient=True) as live:
                choice = ""
                while True:
                    key = read()
                    if key in {"\r", "\n"}:
                        return choice
                    if key in {"", "\x03", "\x04", "\x1a", "\x1b"}:
                        return ""
                    if key in choices or key in {"\x08", "\x7f"}:
                        choice = key if key in choices else ""
                        live.update(panel(choice), refresh=True)

    def print_trace(self, text):
        if not self._trace_lock.acquire(timeout=0.05):
            return False
        try:
            if self._approving:
                if len(self._deferred_trace) < 100:
                    self._deferred_trace.append(text)
                return
            if self._reading_prompt and sys.stderr.isatty():
                print(f"\r\033[K{text}\n{self.prompt}", end="", file=sys.stderr, flush=True)
            else:
                print(text, file=sys.stderr, flush=True)
        finally:
            self._trace_lock.release()

    def can_reveal(self):
        return sys.stdin.isatty() and sys.stdout.isatty()

    def print(self, text: str):
        if self.active and not self._menu_open and threading.current_thread() is not threading.main_thread():
            print(f"\r\033[K{text}")
            print(self.prompt, end="", flush=True)
        else:
            print(text, flush=True)
