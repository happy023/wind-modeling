"""结构化日志事件。

与历史实现（``remote_modeling_executor`` 里的全局 stdout 劫持）的区别：
- 这里是**值对象**，由调用方（任务执行器）主动构造，不依赖任何全局状态；
- 级别取值与前端的 ``success/error/warning/info`` 保持一致，避免两处映射漂移；
- ``seq`` 由持久化层分配，前端据此做「断线补发」（增量拉取）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

__all__ = ["LogLevel", "LogEvent", "normalize_level"]


class LogLevel(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"

    def __str__(self) -> str:  # pragma: no cover - 便于 f-string 与日志输出
        return self.value


_ALIASES = {
    "ok": LogLevel.SUCCESS,
    "done": LogLevel.SUCCESS,
    "succ": LogLevel.SUCCESS,
    "success": LogLevel.SUCCESS,
    "err": LogLevel.ERROR,
    "error": LogLevel.ERROR,
    "fail": LogLevel.ERROR,
    "failed": LogLevel.ERROR,
    "warn": LogLevel.WARNING,
    "warning": LogLevel.WARNING,
    "info": LogLevel.INFO,
    "debug": LogLevel.INFO,
}


def normalize_level(level: Optional[str]) -> LogLevel:
    """把任意输入收敛为标准级别（默认 ``info``）。"""
    key = str(level or "info").strip().lower()
    return _ALIASES.get(key, LogLevel.INFO)


@dataclass(frozen=True, slots=True)
class LogEvent:
    """一条任务日志。``seq`` 为 0 表示尚未持久化分配序号。"""

    job_id: str
    message: str
    level: LogLevel = LogLevel.INFO
    step: Optional[str] = None
    seq: int = 0
    ts: Optional[datetime] = None

    def with_seq(self, seq: int) -> "LogEvent":
        return LogEvent(
            job_id=self.job_id,
            message=self.message,
            level=self.level,
            step=self.step,
            seq=seq,
            ts=self.ts,
        )

    def to_dict(self) -> dict:
        return {
            "seq": self.seq,
            "ts": (self.ts or datetime.now(timezone.utc)).isoformat(),
            "step": self.step,
            "level": self.level.value,
            "message": self.message,
        }