"""主循环只安排执行顺序；具体机制通过构造函数传入。"""

import asyncio

from .models import TurnResult
from ..llm.recovery import RecoveryState, is_prompt_too_long_error


class AgentLoop:
    def __init__(self, *, model, model_name, registry, executor, prompts, context,
                 hooks, goal, events, after_turn, release_assignment, recovery,
                 stop_event, max_turns=40):
        self.model, self.model_name = model, model_name
        self.registry, self.executor = registry, executor
        self.prompts, self.context, self.hooks = prompts, context, hooks
        self.goal, self.events = goal, events
        self.after_turn, self.release_assignment = after_turn, release_assignment
        self.recovery, self.stop_event, self.max_turns = recovery, stop_event, max_turns

    def _finish(self, texts, status, reason=""):
        self.release_assignment()
        return TurnResult("\n\n".join(texts), status, reason)

    def _execute_calls(self, state, calls, active_request):
        results, compact_requested = [], False
        for call in calls:
            output = ("Error: Tool cancelled because the host stopped before execution."
                      if self.stop_event.is_set() else self.executor.execute(call))
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": output})
            compact_requested |= call.name == "compact" and output.startswith("[Compaction requested")
            state.rounds_since_todo = 0 if call.name == "todo_write" else state.rounds_since_todo + 1
        state.messages.append({"role": "user", "content": results})
        if compact_requested and not self.stop_event.is_set():
            state.messages[:] = self.context.compact(state.messages, active_request)

    def run(self, state):
        texts = []
        recovery = RecoveryState(self.model_name)
        max_tokens = 8000
        active_request = state.active_request
        for _ in range(self.max_turns):
            if self.stop_event.is_set():
                self.events.restore()
                return self._finish(texts, "stopped")
            scheduled = self.events.inject(state.messages)
            if scheduled:
                active_request += "\n" + "\n".join(f"Run scheduled task: {prompt}" for prompt in scheduled)
                state.active_request = active_request
            if state.rounds_since_todo >= 3:
                state.messages.append({"role": "user", "content": "<reminder>Update your todos.</reminder>"})
                state.rounds_since_todo = 0
            try:
                self.context.prepare(state.messages, active_request)
                if self.stop_event.is_set():
                    self.events.restore()
                    return self._finish(texts, "stopped")
                system = self.prompts.build(state)
                if self.stop_event.is_set():
                    self.events.restore()
                    return self._finish(texts, "stopped")
                response = self.recovery.call(lambda name: self.model.complete(
                    state.messages, system=system, tools=self.registry.schemas(),
                    max_tokens=max_tokens, model=name), recovery)
            except Exception as exc:
                if is_prompt_too_long_error(exc) and not recovery.has_attempted_reactive_compact:
                    state.messages[:] = self.context.reactive_compact(state.messages, active_request)
                    recovery.has_attempted_reactive_compact = True
                    continue
                self.events.restore()
                state.messages.append({"role": "assistant", "content": [{"type": "text", "text": f"[Error] {type(exc).__name__}"}]})
                texts.append(f"[Error] {type(exc).__name__}")
                return self._finish(texts, "error", f"Model call failed: {type(exc).__name__}")
            state.total_tokens += response.input_tokens + response.output_tokens
            if self.stop_event.is_set():
                self.events.restore()
                return self._finish(texts, "stopped")
            self.events.acknowledge()
            if response.stop_reason == "max_tokens" and not recovery.has_escalated:
                max_tokens, recovery.has_escalated = 16000, True
                continue
            if response.stop_reason != "max_tokens":
                max_tokens, recovery.has_escalated = 8000, False
            state.messages.append({"role": "assistant", "content": response.content})
            if response.text:
                texts.append(response.text)
            if response.tool_calls:
                self._execute_calls(state, response.tool_calls, active_request)
                if self.stop_event.is_set():
                    self.events.restore()
                    return self._finish(texts, "stopped")
                continue
            if response.stop_reason == "max_tokens":
                if recovery.recovery_count >= 2:
                    return self._finish(texts, "limit", "模型输出持续达到 max_tokens 上限，请检查进度后继续。")
                state.messages.append({"role": "user", "content": "Continue from the previous response. Do not repeat completed work."})
                recovery.recovery_count += 1
                continue
            max_tokens, recovery.has_escalated = 8000, False
            self.hooks.trigger("Stop", state.messages)
            if self.stop_event.is_set():
                return self._finish(texts, "stopped")
            decision = asyncio.run(self.goal.evaluate_after_turn(state.messages, background_running=self.events.has_running_work()))
            if self.stop_event.is_set():
                return self._finish(texts, "stopped")
            if decision.action == "block":
                state.messages.append({"role": "user", "content": decision.reason})
                continue
            self.after_turn(state.messages)
            return self._finish(texts, decision.action, decision.reason)
        self.events.restore()
        return self._finish(texts, "limit", f"已达到 MAX_TURNS={self.max_turns}，目标在当前会话保留，可检查后继续。")
