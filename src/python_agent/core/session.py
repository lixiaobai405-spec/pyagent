"""会话持有历史和生命周期，机制对象由 bootstrap 显式注入。"""

import threading
from .models import SessionState, TurnResult


class AgentSession:
    def __init__(self, components):
        self.components = components
        self.state = SessionState()
        self._lock = threading.Lock()
        self._event_thread = None
        self.closed = False

    @property
    def history(self):
        return self.state.messages

    @property
    def goal(self):
        return self.components.goal

    def submit(self, query):
        if self.closed:
            raise RuntimeError("Session is closed")
        with self._lock:
            if self.closed:
                raise RuntimeError("Session is closed")
            query = query.strip()
            if not query:
                return TurnResult("", "idle")
            query, result = self.components.commands.handle(query, self.state)
            if result is not None:
                return result
            self.goal.begin_query()
            self.state.active_request = query
            self.components.hooks.trigger("UserPromptSubmit", query)
            self.history.append({"role": "user", "content": query})
            return self.components.loop.run(self.state)

    def poll_events(self):
        with self._lock:
            if self.closed or not self.components.events.has_pending():
                return None
            return self.components.loop.run(self.state)

    def has_running_work(self):
        return self.components.events.has_running_work()

    def needs_input(self):
        return self.components.events.needs_input()

    def start_events(self, on_result):
        if self._event_thread is not None:
            return
        self.components.scheduler.start()
        def worker():
            while not self.components.stop_event.wait(0.5):
                try:
                    result = self.poll_events()
                    if result is not None:
                        on_result(result)
                except Exception as exc:
                    on_result(TurnResult("", "error", f"异步事件处理失败：{type(exc).__name__}"))
        self._event_thread = threading.Thread(target=worker, daemon=True)
        self._event_thread.start()

    def close(self):
        if self.closed:
            return
        self.closed = True
        components = self.components
        components.stop_event.set()
        components.background.close()
        components.teams.close()
        components.scheduler.close()
        if self._event_thread is not None:
            self._event_thread.join(timeout=2)
        busy = (self._event_thread is not None and self._event_thread.is_alive()) or any(t.is_alive() for t in components.teams.threads.values())
        if components.owns_client and not busy:
            components.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
