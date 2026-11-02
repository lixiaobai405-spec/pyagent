"""协调终端输入；后台线程只能输出，不能抢占交互审批。"""

import threading


class ConsoleBroker:
    def __init__(self, reader=None):
        self.reader = reader
        self.active = False
        self.prompt = "python-agent >> "
        self._input_lock = threading.Lock()

    def ask(self, prompt: str | None = None) -> str:
        with self._input_lock:
            return (self.reader or input)(self.prompt if prompt is None else prompt)

    def print(self, text: str):
        if self.active and threading.current_thread() is not threading.main_thread():
            print(f"\r\033[K{text}")
            print(self.prompt, end="", flush=True)
        else:
            print(text)
