"""把后台、调度和团队结果送回同一会话；事件本身不决定任务完成。"""

import json


class RuntimeEvents:
    def __init__(self, background, scheduler, teams):
        self.background, self.scheduler, self.teams = background, scheduler, teams
        self.pending_scheduled = []

    def has_pending(self):
        return self.background.has_pending() or self.scheduler.has_pending() or self.teams.bus.peek("lead")

    def has_running_work(self):
        return self.background.has_running() or self.teams.has_running_work() or self.teams.needs_input()

    def needs_input(self):
        return self.teams.needs_input() and not self.background.has_running() and not self.teams.has_running_work()

    def inject(self, messages):
        fired = self.scheduler.consume_queue()
        self.pending_scheduled.extend(fired)
        for job in fired:
            messages.append({"role": "user", "content": f"[Scheduled] {job.prompt}"})
        for note in self.background.collect_results():
            messages.append({"role": "user", "content": [{"type": "text", "text": note}]})
        team_events = self.teams.drain_events()
        if team_events:
            messages.append({"role": "user", "content": "[Team events]\n" + json.dumps(team_events, ensure_ascii=False)})
        return [job.prompt for job in fired]

    def acknowledge(self):
        self.scheduler.acknowledge(self.pending_scheduled)
        self.pending_scheduled.clear()

    def restore(self):
        self.scheduler.restore(self.pending_scheduled)
        self.pending_scheduled.clear()
