"""会话持有历史和生命周期，机制对象由 bootstrap 显式注入。"""

from contextlib import contextmanager, nullcontext, suppress
from collections import deque
from copy import deepcopy
import threading

from .events import HandoffBlocked
from .models import SessionState, TurnResult
from ..mechanisms.attachments import AttachmentError, validate_attachment_limits
from ..mechanisms.attachment_store import attachment_refs
from ..llm.attachment_input import supports_image_input


class SessionHandoff:
    def __init__(self, session):
        self._session = session
        self._finished = False

    @property
    def finished(self):
        return self._finished

    def finish(self, successor, *, publish=None, publication_completed=None):
        """通过最后一次复查后发布目标，并让旧会话保持暂停直至关闭。"""
        session = self._session
        with session._lock:
            if self._finished or session._handoff is not self or session.closed:
                raise HandoffBlocked("当前会话无法继续交接。")
            successor_dispatching = successor._event_thread is not None and successor._events_ready.is_set()
            if successor is session or successor.closed or successor_dispatching:
                raise ValueError("目标会话必须在启用事件处理前完成交接。")
            session.components.events.check_handoff()
            session.components.scheduler.transfer_fired_markers(successor.components.scheduler)
            try:
                if publish is not None:
                    publish()
                self._finished = True
            except KeyboardInterrupt:
                if publication_completed is None or not publication_completed():
                    raise
                self._finished = True


class AgentSession:
    def __init__(self, components, *, managed_writer=None, initial_messages=None, recent_requests=(),
                 attachment_store=None):
        self.components = components
        self.state = SessionState(messages=initial_messages if initial_messages is not None else [])
        self._managed_writer = managed_writer
        self._committed_messages = deepcopy(self.state.messages) if managed_writer is not None else None
        self._has_uncommitted_turn = False
        self._completed_questions = []
        self._recent_requests = deque(recent_requests, maxlen=2)
        self._questions_lock = threading.Lock()
        self._lock = threading.Lock()
        self._event_thread = None
        self._events_ready = threading.Event()
        self._events_ready.set()
        self._handoff = None
        self.closed = False
        self.attachment_store = attachment_store
        self.last_submission_completed = False

    @property
    def history(self):
        return self.state.messages

    @property
    def goal(self):
        return self.components.goal

    def completed_questions(self):
        """取出临时会话已完成的普通用户问答，顺序独立于上下文压缩。"""
        with self._questions_lock:
            return [dict(question) for question in self._completed_questions]

    @contextmanager
    def prepare_handoff(self):
        """在本地准备目标期间暂停当前会话的事件，退出时按结果恢复或保持暂停。"""
        if not self._lock.acquire(blocking=False):
            raise HandoffBlocked("当前会话还有轮次正在执行。")
        try:
            if self.closed or self._handoff is not None:
                raise HandoffBlocked("当前会话无法开始交接。")
            self.components.events.pause_for_handoff()
            handoff = self._handoff = SessionHandoff(self)
        finally:
            self._lock.release()
        try:
            yield handoff
        finally:
            with self._lock:
                if not handoff._finished:
                    self.components.events.resume_dispatch()
                    self._handoff = None

    def missing_attachments(self):
        if self.attachment_store is None:
            return ()
        messages = self._committed_messages if self._has_uncommitted_turn else self.history
        return tuple(ref for ref in dict.fromkeys(attachment_refs(messages))
                     if not self.attachment_store.available(ref))

    def attachment_history(self):
        return self._managed_writer.history() if self._managed_writer is not None else self.completed_questions()

    def _prepare_attachment_turn(self, attachments, skip_missing):
        validate_attachment_limits(attachments)
        missing = [ref for ref in self.missing_attachments() if ref.attachment_id not in skip_missing]
        if missing:
            raise AttachmentError("会话附件缺失：" + "、".join(ref.name for ref in missing) + "。")
        settings = self.components.settings
        refs = (*attachment_refs(self.history), *(item.ref for item in attachments))
        if any(ref.kind == "image" and ref.attachment_id not in skip_missing for ref in refs):
            if not supports_image_input(settings.protocol, settings.base_url, settings.model):
                raise AttachmentError("当前模型不支持图片，请选择支持图片的模型或移除图片。")

    def submit(self, query, *, require_verification=None, attachments=(), skip_missing=()):
        if self.closed:
            raise RuntimeError("Session is closed")
        with self._lock:
            if self.closed:
                raise RuntimeError("Session is closed")
            if self._handoff is not None:
                raise HandoffBlocked("当前会话正在交接。")
            self.last_submission_completed = False
            original_query, query = query, query.strip()
            if not query:
                return TurnResult("", "idle")
            # 纯查询命令不覆盖最近一次模型轮次；手动压缩单独计量。
            if query == "/compact":
                return self._run_turn(self._compact, "compact")
            query, result = self.components.commands.handle(query, self.state,
                                                            run_mcp=lambda action: self._run_turn(action, "mcp"))
            if result is not None:
                return result
            loop = self.components.loop
            strict = loop.require_verification if require_verification is None else require_verification
            if strict and (loop.verification is None or not loop.verification.has_required_checks):
                return TurnResult("", "verification_incomplete",
                                  "项目验收需要在 .pyagent/verification.toml 配置至少一个必跑检查。")
            if self._managed_writer is not None and self._has_uncommitted_turn:
                # Waiting notifications may use live messages before the next ordinary input.
                self.state.messages = deepcopy(self._committed_messages)
            return self._submit_message(query, original_query, strict, tuple(attachments), frozenset(skip_missing))

    def _compact(self):
        save = self._managed_writer is not None and any(attachment_refs(self._committed_messages))
        if save and self._has_uncommitted_turn:
            self.state.messages = deepcopy(self._committed_messages)
        result = self.components.commands.handle("/compact", self.state)[1]
        if save:
            try:
                self._managed_writer.save_compacted_context(self.history)
            except (OSError, ValueError):
                self.state.messages = deepcopy(self._committed_messages)
                return TurnResult("", "error", "无法保存压缩后的会话上下文。请检查用户数据目录及权限。")
            self._committed_messages = deepcopy(self.history)
            self._has_uncommitted_turn = False
        return result

    def _submit_message(self, query, original_query, strict, attachments, skip_missing):
        if self.attachment_store is not None:
            self._prepare_attachment_turn(attachments, skip_missing)
        elif attachments:
            raise AttachmentError("当前会话没有附件存储。")
        before = deepcopy(self.history) if attachments else None
        staged = []
        try:
            for item in attachments:
                existed = self.attachment_store.available(item.ref)
                ref = self.attachment_store.write(item)
                if not existed:
                    staged.append(ref)
            if self._managed_writer is not None:
                self._has_uncommitted_turn = True
            self.goal.begin_query()
            self.state.active_request = query
            self.components.hooks.trigger("UserPromptSubmit", query)
            refs = tuple(item.ref for item in attachments)
            content = ([{"type": "text", "text": query},
                        *({"type": "attachment", "ref": ref.to_dict()} for ref in refs)] if refs else query)
            self.history.append({"role": "user", "content": content})
            scope = self.attachment_store.skip(skip_missing) if self.attachment_store else nullcontext()
            with scope:
                return self._run_turn(
                    lambda: self.components.loop.run(
                        self.state, user_request=original_query, require_verification=strict,
                        recent_requests=tuple(self._recent_requests)), "user", original_query, refs,
                )
        finally:
            if before is not None and not self.last_submission_completed:
                self.state.messages = before
                for ref in staged:
                    self.attachment_store.discard(ref)

    def _run_turn(self, call, kind, original_query=None, attachments=()):
        with self.components.usage.recorder.turn() as turn_id, self.components.trace.turn(turn_id, kind) as run:
            status = "error"
            try:
                if run is not None and original_query is not None:
                    run.user_input(original_query)
                result = call()
                status = result.status
                if kind == "user" and result.final_text is not None and not self.components.stop_event.is_set():
                    self.last_submission_completed = self._record_completed_question(
                        turn_id, original_query, result.final_text, attachments)
                return result
            except KeyboardInterrupt:
                status = "stopped"
                raise
            finally:
                if run is not None:
                    run.finish(status)
                self._show_usage()

    def _record_completed_question(self, turn_id, question, answer, attachments=()):
        metadata = {"attachments": [ref.to_dict() for ref in attachments]} if attachments else {}
        if self._managed_writer is None:
            with self._questions_lock:
                self._completed_questions.append({"turn_id": turn_id, "question": question, "answer": answer,
                                                  **metadata})
            self._recent_requests.append(question)
            return True
        snapshot = deepcopy(self.history)
        options = {"attachments": attachments} if attachments else {}
        try:
            self._managed_writer.save_turn(turn_id=turn_id, question=question, answer=answer, messages=snapshot,
                                           **options)
        except (OSError, ValueError, TypeError, KeyboardInterrupt) as exc:
            committed = False
            with suppress(OSError, ValueError, TypeError, AttributeError):
                committed = self._managed_writer.has_committed(turn_id)
            if not committed:
                if isinstance(exc, KeyboardInterrupt):
                    raise
                self.components.console.print("会话保存失败。下次可从上一个完整轮次恢复。")
                return False
        self._committed_messages = snapshot
        self._has_uncommitted_turn = False
        self._recent_requests.append(question)
        return True

    def _show_usage(self):
        try:
            summary = self.components.usage.report_turn_summary()
            if summary:
                self.components.console.print(summary)
        except Exception:
            self.components.console.print("用量账本读取失败，统计不完整；模型执行结果已保留。")

    def poll_events(self):
        with self._lock:
            if (self.closed or self._handoff is not None or not self._events_ready.is_set()
                    or not self.components.events.has_pending()):
                return None
            return self._run_turn(lambda: self.components.loop.run(
                self.state, recent_requests=tuple(self._recent_requests)), "notification")

    def has_running_work(self):
        return self.components.events.has_running_work()

    def needs_input(self):
        return self.components.events.needs_input()

    def start_events(self, on_result, *, paused=False):
        """启动运行线程；暂存的目标会话要等发布后才开始处理事件。"""
        def worker():
            while not self.components.stop_event.wait(0.5):
                try:
                    result = self.poll_events()
                    if result is not None:
                        on_result(result)
                except Exception as exc:
                    on_result(TurnResult("", "error", f"异步事件处理失败：{type(exc).__name__}"))

        scheduler = self.components.scheduler
        with self._lock:
            if self._event_thread is None:
                if paused:
                    self._events_ready.clear()
                    scheduler.pause_dispatch()
                scheduler.start()
                thread = threading.Thread(target=worker, name="agent-events", daemon=True)
                thread.start()
                self._event_thread = thread
            if not paused and not self._events_ready.is_set():
                scheduler.resume_dispatch()
                self._events_ready.set()

    def close(self):
        if self.closed:
            return
        self.closed = True
        components = self.components
        components.stop_event.set()
        try:
            components.mcp.close()
        except RuntimeError as error:
            components.console.print(f"[MCP] {error}")
        components.background.close()
        components.teams.close()
        components.scheduler.close()
        if self._event_thread is not None:
            self._event_thread.join(timeout=2)
        busy = (self._event_thread is not None and self._event_thread.is_alive()) or any(t.is_alive() for t in components.teams.threads.values())
        if components.web is not None and not busy:
            components.web.close()
        if components.owns_client and not busy:
            components.client.close()
        if self.attachment_store is not None and not busy:
            self.attachment_store.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
