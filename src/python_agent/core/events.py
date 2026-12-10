"""把后台、调度和团队结果送回同一会话；事件本身不决定任务完成。"""

import json


class HandoffBlocked(RuntimeError):
    """旧会话还有工作，处理完成后可以重新确认。"""


class RuntimeEvents:
    def __init__(self, background, scheduler, teams, trace=None):
        self.background, self.scheduler, self.teams = background, scheduler, teams
        self.trace = trace
        self.pending_scheduled = []
        self._unacknowledged_notifications = []

    def has_pending(self):
        # Deferred notifications alone should not trigger another automatic request.
        return self.background.has_pending() or self.scheduler.has_pending() or self.teams.bus.peek("lead")

    def has_running_work(self):
        return self.background.has_running() or self.teams.has_running_work() or self.teams.needs_input()

    def needs_input(self):
        return self.teams.needs_input() and not self.background.has_running() and not self.teams.has_running_work()

    def check_handoff(self):
        if self.background.has_running():
            raise HandoffBlocked("还有后台命令正在运行。")
        blocker = self.teams.handoff_blocker()
        if blocker is not None:
            raise HandoffBlocked(blocker)
        if self._unacknowledged_notifications:
            raise HandoffBlocked("还有尚未处理的运行结果。请在当前会话提交一条普通消息以重试。")
        if self.pending_scheduled or self.has_pending():
            raise HandoffBlocked("还有尚未处理的运行结果。")

    def pause_for_handoff(self):
        blocker = self.teams.pause_dispatch()
        if blocker is not None:
            raise HandoffBlocked(blocker)
        try:
            self.scheduler.pause_dispatch()
            self.check_handoff()
        except BaseException:
            self.resume_dispatch()
            raise

    def resume_dispatch(self):
        self.teams.resume_dispatch()
        self.scheduler.resume_dispatch()

    def inject(self, messages, *, include_scheduled):
        fired = self.scheduler.consume_queue() if include_scheduled else []
        self.pending_scheduled.extend(fired)
        for job in fired:
            messages.append({"role": "user", "content": f"[Scheduled] {job.prompt}"})
        for note in self.background.collect_results():
            if self.trace is not None:
                self.trace.notification(note)
            self._unacknowledged_notifications.append(
                {"role": "user", "content": [{"type": "text", "text": str(note)}]})
        team_events = self.teams.drain_events()
        if team_events:
            self._unacknowledged_notifications.append(
                {"role": "user", "content": "[Team events]\n" + json.dumps(team_events, ensure_ascii=False)})
        # The failed attempt may still be in live history, or the session may have
        # rolled back to its committed checkpoint before the next user turn.
        for notification in self._unacknowledged_notifications:
            if notification not in messages:
                messages.append(notification)
        return [job.prompt for job in fired]

    def acknowledge(self):
        self.scheduler.acknowledge(self.pending_scheduled)
        self.pending_scheduled.clear()
        self._unacknowledged_notifications.clear()

    def restore(self):
        self.scheduler.restore(self.pending_scheduled)
        self.pending_scheduled.clear()
