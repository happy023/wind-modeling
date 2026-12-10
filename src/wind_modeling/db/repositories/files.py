"""任务文件仓储（上传件与生成物清单）。"""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import JobFileRow
from ...core.ids import new_id

__all__ = ["FileRepository"]


class FileRepository:
    def __init__(self) -> None:
        self._new_id = new_id

    def add_many(
        self,
        session: Session,
        job_id: str,
        *,
        role: str,
        files: Sequence[tuple[str, int, str]],
    ) -> list[JobFileRow]:
        rows = [
            JobFileRow(
                id=self._new_id(),
                job_id=job_id,
                role=role,
                rel_path=rel_path,
                size=int(size),
                sha256=sha256 or "",
                created_at=utcnow(),
            )
            for rel_path, size, sha256 in files
        ]
        session.add_all(rows)
        session.flush()
        return rows

    def list(
        self, session: Session, job_id: str, *, role: Optional[str] = None
    ) -> list[JobFileRow]:
        stmt = select(JobFileRow).where(JobFileRow.job_id == job_id)
        if role:
            stmt = stmt.where(JobFileRow.role == role)
        stmt = stmt.order_by(JobFileRow.rel_path.asc())
        return list(session.scalars(stmt))

    def total_size(self, session: Session, job_id: str, *, role: str = "input") -> int:
        stmt = select(func.coalesce(func.sum(JobFileRow.size), 0)).where(
            JobFileRow.job_id == job_id, JobFileRow.role == role
        )
        return int(session.scalar(stmt) or 0)

    def delete_for_job(self, session: Session, job_id: str) -> int:
        rows = list(session.scalars(select(JobFileRow).where(JobFileRow.job_id == job_id)))
        for row in rows:
            session.delete(row)
        return len(rows)