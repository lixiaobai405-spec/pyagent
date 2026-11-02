"""Hooks（钩子）让扩展代码挂在明确的生命周期位置。"""


class HookRegistry:
    EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")

    def __init__(self):
        self._callbacks = {event: [] for event in self.EVENTS}

    def register(self, event, callback):
        self._callbacks[event].append(callback)

    def trigger(self, event, *args):
        for callback in self._callbacks.get(event, []):
            result = callback(*args)
            if result:
                return result
        return None
