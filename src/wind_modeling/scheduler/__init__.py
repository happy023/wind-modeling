"""调度层：排队、派发、巡检、失败转移（任务状态的唯一写入方）。"""

from __future__ import annotations

from .scheduler import DISPATCH_GRACE_SECONDS, Scheduler, TickReport

__all__ = ["DISPATCH_GRACE_SECONDS", "Scheduler", "TickReport"]