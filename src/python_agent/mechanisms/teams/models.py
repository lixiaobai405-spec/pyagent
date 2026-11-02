"""每个 TeamService 独立持有的队友、审批和线程状态。"""
import threading
from dataclasses import dataclass, field


@dataclass
class TeamState:
    active: dict[str, str] = field(default_factory=dict)
    plan_gates: dict[str, str] = field(default_factory=dict)
    plan_request_ids: dict[str, str] = field(default_factory=dict)
    threads: dict[str, threading.Thread] = field(default_factory=dict)
