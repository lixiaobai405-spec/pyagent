"""主循环只安排执行顺序；具体机制通过构造函数传入。"""

import asyncio
import json
from datetime import datetime

from .models import ShellApprovalUnavailable, TurnResult
from ..llm.recovery import OpenAIProxyError, RecoveryState, is_prompt_too_long_error
from ..mechanisms.attachments import AttachmentError


class AgentLoop:
    def __init__(self, *, model, model_name, registry, executor, prompts, context,
                 hooks, goal, events, after_turn, release_assignment, recovery,
                 stop_event, max_turns=40, trace=None, verification=None, require_verification=False,
                 repetition=None):
        self.model, self.model_name = model, model_name
        self.registry, self.executor = registry, executor
        self.prompts, self.context, self.hooks = prompts, context, hooks
        self.goal, self.events = goal, events
        self.after_turn, self.release_assignment = after_turn, release_assignment
        self.recovery, self.stop_event, self.max_turns = recovery, stop_event, max_turns
        self.trace = trace
        self.verification = verification
        self.require_verification = require_verification
        self.repetition = repetition

    def _finish(self, texts, status, reason="", unshown=None, final_text=None):
        self.release_assignment()
        display_text = "\n\n".join(unshown) if unshown != texts and unshown is not None else None
        return TurnResult("\n\n".join(texts), status, reason, display_text, final_text)

    def _execute_calls(self, state, calls, active_request):
        results, compact_requested = [], False
        shell_block = None
        for call in calls:
            if self.stop_event.is_set():
                output = "Error: Tool cancelled because the host stopped before execution."
            elif shell_block is not None and call.name in {"bash", "verify_project"}:
                output = shell_block
            else:
                # The main session owns approval in both user and event turns.
                request = self.trace.main_request if self.trace is not None else None
                output = self.executor.execute(call, foreground=True, request=request)
            if isinstance(output, ShellApprovalUnavailable):
                shell_block = output
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": str(output)})
            compact_requested |= call.name == "compact" and output.startswith("[Compaction requested")
        state.messages.append({"role": "user", "content": results})
        if compact_requested and not self.stop_event.is_set():
            state.messages[:] = self.context.compact(state.messages, active_request)
        return shell_block

    def run(self, state, *, user_request=None, recent_requests=(), require_verification=None):
        turn_started_at = datetime.now()
        texts = []
        unshown = []
        def finish(status, reason="", final_text=None):
            return self._finish(texts, status, reason, unshown, final_text)

        recovery = RecoveryState(self.model_name)
        max_tokens = 8000
        active_request = state.active_request
        user_turn = user_request is not None
        if user_turn:
            strict = self.require_verification if require_verification is None else require_verification
            if strict and (self.verification is None or not self.verification.has_required_checks):
                return finish("verification_incomplete", "项目验收配置未声明必跑检查。")
            if self.verification is not None:
                self.verification.begin_query(required=strict)
            if self.repetition is not None:
                self.repetition.begin_query()
        verification_reprompted = False
        shell_block = None
        approval_reason = "Shell 审批通道不可用。请在可审批的终端提交新的用户请求继续。"
        recall = None
        repeat_notices = []

        def complete(model_name):
            if self.stop_event.is_set():
                return None
            system = self.prompts.build(state, turn_started_at=turn_started_at, recall=recall)
            if self.stop_event.is_set():
                return None
            if shell_block is None:
                tools = self.registry.schemas()
            else:
                system += ("\nShell approval is unavailable. Summarize the work already completed, "
                           "the command that could not start, and what the user needs to do to continue.")
                tools = None
            if self.verification is not None and (pending := self.verification.pending(refresh=False)):
                system += ("\nRequired project checks still outstanding: " + json.dumps(pending, ensure_ascii=False)
                           + ". Use verify_project for those checks or report the actual blocker. "
                             "A passing unrelated shell command does not close these checks.")
            if repeat_notices:
                system += "\nTool progress observations from the host:\n" + "\n".join(repeat_notices)
            return self.model.complete(state.messages, system=system, tools=tools,
                                       max_tokens=max_tokens, model=model_name)

        for _ in range(self.max_turns):
            if self.stop_event.is_set():
                self.events.restore()
                return finish("stopped")
            scheduled = (self.events.inject(state.messages, include_scheduled=not user_turn)
                         if shell_block is None else [])
            if recall is None:
                recall = self.prompts.start_recall(user_request, recent_requests, scheduled)
            elif scheduled:
                recall.suspended = True
            if scheduled:
                active_request += "\n" + "\n".join(f"Run scheduled task: {prompt}" for prompt in scheduled)
                state.active_request = active_request
            repeat_notices = self.repetition.take_notices() if self.repetition is not None else []
            try:
                self.context.prepare(state.messages, active_request)
                if self.stop_event.is_set():
                    self.events.restore()
                    return finish("stopped")
                response = self.recovery.call(complete, recovery)
            except Exception as exc:
                if shell_block is not None:
                    self.events.restore()
                    return finish("needs_input", approval_reason)
                if is_prompt_too_long_error(exc):
                    if self.context.limit is None:
                        self.events.restore()
                        return finish("error", "完整输入超过模型上下文窗口，本轮已停止。可缩小读取范围或开启新会话。")
                    if not recovery.has_attempted_reactive_compact:
                        state.messages[:] = self.context.reactive_compact(state.messages, active_request)
                        recovery.has_attempted_reactive_compact = True
                        continue
                self.events.restore()
                error_text = f"[Error] {type(exc).__name__}"
                state.messages.append({"role": "assistant", "content": [{"type": "text", "text": error_text}]})
                texts.append(error_text)
                unshown.append(error_text)
                reason = (str(exc) if isinstance(exc, (OpenAIProxyError, AttachmentError))
                          else f"Model call failed: {type(exc).__name__}")
                return finish("error", reason)
            if response is not None:
                state.total_tokens += response.input_tokens + response.output_tokens
                if self.trace is not None:
                    self.trace.reply(response)
            if self.stop_event.is_set():
                self.events.restore()
                return finish("stopped")
            self.events.acknowledge()
            if shell_block is not None:
                summary = response.text
                if summary.strip():
                    state.messages.append({"role": "assistant", "content": [{"type": "text", "text": summary}]})
                    texts.append(summary)
                    unshown.append(summary)
                final_text = summary if response.is_complete and summary.strip() else None
                return finish("needs_input", approval_reason, final_text)
            if response.stop_reason == "max_tokens" and not recovery.has_escalated:
                max_tokens, recovery.has_escalated = 16000, True
                continue
            if response.stop_reason != "max_tokens":
                max_tokens, recovery.has_escalated = 8000, False
            state.messages.append({"role": "assistant", "content": response.content})
            if response.text:
                texts.append(response.text)
                if not (response.tool_calls and self.trace and self.trace.action(response.text)):
                    unshown.append(response.text)
            if response.tool_calls:
                shell_block = self._execute_calls(state, response.tool_calls, active_request)
                if self.stop_event.is_set():
                    self.events.restore()
                    return finish("stopped")
                continue
            if response.stop_reason == "max_tokens":
                if recovery.recovery_count >= 2:
                    return finish("limit", "模型输出持续达到 max_tokens 上限，请检查进度后继续。")
                state.messages.append({"role": "user", "content": "Continue from the previous response. Do not repeat completed work."})
                recovery.recovery_count += 1
                continue
            max_tokens, recovery.has_escalated = 8000, False
            if self.verification is not None and (pending := self.verification.pending()):
                if response.text and unshown and unshown[-1] == response.text:
                    unshown.pop()
                reason = "项目验收待完成：" + ", ".join(f"{name} ({status})" for name, status in pending.items())
                if "running" in pending.values():
                    return finish("defer", reason)
                if not verification_reprompted and _ + 1 < self.max_turns:
                    verification_reprompted = True
                    continue
                return finish("verification_incomplete", reason)
            self.hooks.trigger("Stop", state.messages)
            if self.stop_event.is_set():
                return finish("stopped")
            decision = asyncio.run(self.goal.evaluate_after_turn(state.messages, background_running=self.events.has_running_work()))
            if self.stop_event.is_set():
                return finish("stopped")
            if decision.action == "block":
                state.messages.append({"role": "user", "content": decision.reason})
                continue
            self.after_turn(state.messages, user_request=user_request)
            final_text = None
            if (decision.action in {"allow", "achieved"} and response.is_complete
                    and response.stop_reason in {"end_turn", "stop_sequence", "refusal"} and response.text.strip()):
                final_text = response.text
            return finish(decision.action, decision.reason, final_text)
        self.events.restore()
        if shell_block is not None:
            return finish("needs_input", approval_reason)
        return finish("limit", f"已达到 MAX_TURNS={self.max_turns}，目标在当前会话保留，可检查后继续。")
