"""日志仓储：批量写入 + 按 ``since_seq`` 增量读取。"""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import JobLogRow
from ...core.logs import LogEvent

__all__ = ["LogRepository"]


class LogRepository:
    def __init__(self) -> None:
        pass

    def append_many(self, session: Session, job_id: str, events: Sequence[LogEvent]) -> list[int]:
        """批量落库并分配连续 ``seq``。

        ``seq`` 由「当前最大值 + 序号」得出：调度器是任务日志的唯一写者，
        且同一任务的日志在单线程内顺序追加，因此无需行锁（SQLite 也不支持）。
        """
        if not events:
            return []
        current = self.last_seq(session, job_id)
        rows: list[JobLogRow] = []
        seqs: list[int] = []
        for offset, event in enumerate(events, start=1):
            seq = max(event.seq, 0) or current + offset
            rows.append(
                JobLogRow(
                    job_id=job_id,
                    seq=seq,
                    level=event.level.value,
                    step=event.step,
                    message=event.message,
                    ts=event.ts or utcnow(),
                )
            )
            seqs.append(seq)
        session.add_all(rows)
        session.flush()
        return seqs

    def last_seq(self, session: Session, job_id: str) -> int:
        stmt = select(func.max(JobLogRow.seq)).where(JobLogRow.job_id == job_id)
        return int(session.scalar(stmt) or 0)

    def tail(
        self,
        session: Session,
        job_id: str,
        *,
        since_seq: int = 0,
        limit: int = 1000,
        levels: Optional[Sequence[str]] = None,
    ) -> list[JobLogRow]:
        stmt = select(JobLogRow).where(JobLogRow.job_id == job_id, JobLogRow.seq > int(since_seq))
        if levels:
            stmt = stmt.where(JobLogRow.level.in_([str(x) for x in levels]))
        stmt = stmt.order_by(JobLogRow.seq.asc()).limit(max(1, min(int(limit), 5000)))
        return list(session.scalars(stmt))

    def count(self, session: Session, job_id: str) -> int:
        stmt = select(func.count()).select_from(JobLogRow).where(JobLogRow.job_id == job_id)
        return int(session.scalar(stmt) or 0)

    def delete_job_logs(self, session: Session, job_id: str) -> int:
        rows = list(
            session.scalars(select(JobLogRow).where(JobLogRow.job_id == job_id))
        )
        for row in rows:
            session.delete(row)
        return len(rows)