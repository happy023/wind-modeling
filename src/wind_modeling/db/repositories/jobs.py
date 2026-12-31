"""任务仓储。调度器（``scheduler``）是唯一有权修改执行状态的角色。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import JobEventRow, JobRow
from ...core.errors import JobStateError
from ...core.ids import new_id
from ...core.job import JobStatus, JobStep, can_transition
from ...core.worker import normalize_version_request

__all__ = ["JobRepository"]


class JobRepository:
    """任务仓储。

    状态迁移统一用**条件更新**（``UPDATE ... WHERE id=? AND status IN (...)``），
    不使用 ``SELECT ... FOR UPDATE``（SQLite 不支持），靠 ``rowcount`` 判定是否
    由本调用方赢得竞争——这在 SQLite / PostgreSQL / MySQL 上语义一致。
    """

    def __init__(self) -> None:
        self._new_id = new_id

    # ---- 创建 / 草稿转正 --------------------------------------------
    def create(
        self,
        session: Session,
        *,
        requested_version: Optional[str] = None,
        preferred_worker_id: Optional[str] = None,
        model_classes: Sequence[str] = (),
        file_count: int = 0,
        input_bytes: int = 0,
        label: str = "",
        submitted_by: str = "",
        owner_user_id: Optional[str] = None,
        priority: int = 0,
        status: JobStatus = JobStatus.QUEUED,
        step: str = "pending",
        job_id: Optional[str] = None,
        source_encoding: str = "utf-8",
    ) -> JobRow:
        now = utcnow()
        version_raw = str(requested_version or "")
        preferred = str(preferred_worker_id or "").strip() or None
        owner = str(owner_user_id or "").strip() or None
        encoding = (source_encoding or "utf-8").strip().lower() or "utf-8"
        row = JobRow(
            id=job_id or self._new_id(),
            status=status.value,
            step=step,
            requested_version=normalize_version_request(requested_version),
            requested_version_raw=version_raw,
            worker_id=None,
            preferred_worker_id=preferred,
            owner_user_id=owner,
            priority=int(priority or 0),
            enqueue_ms=int(now.timestamp() * 1000),
            attempt=0,
            cancel_requested=False,
            label=label or "",
            submitted_by=submitted_by or "",
            model_classes=list(model_classes),
            file_count=int(file_count),
            input_bytes=int(input_bytes),
            source_encoding=encoding,
            error=None,
            cleanup_warning=None,
            log_count=0,
            created_at=now,
            updated_at=now,
            started_at=now if status not in (JobStatus.QUEUED, JobStatus.DRAFT) else None,
            finished_at=None,
        )
        session.add(row)
        session.flush()
        self.append_event(session, row.id, "", status.value, None, "任务创建")
        return row

    def finalize_draft(
        self,
        session: Session,
        job_id: str,
        *,
        model_classes: Sequence[str],
        file_count: int,
        input_bytes: int,
    ) -> bool:
        """草稿 → 正式排队（文件已就位）。

        ``DRAFT → QUEUED`` 只允许走这一次，因此天然幂等保护：重复提交会因
        状态不匹配而返回 ``False``。
        """
        return self.transition(
            session,
            job_id,
            from_statuses=[JobStatus.DRAFT],
            to_status=JobStatus.QUEUED,
            step=JobStep.PENDING.value,
            note="文件就位，进入排队",
        )

    # ---- 查询 -------------------------------------------------------
    def get(self, session: Session, job_id: str) -> Optional[JobRow]:
        return session.get(JobRow, job_id)

    def list(
        self,
        session: Session,
        *,
        statuses: Optional[Iterable[JobStatus | str]] = None,
        requested_version: Optional[str] = None,
        worker_id: Optional[str] = None,
        submitted_by: Optional[str] = None,
        owner_user_id: Optional[str] = None,
        guest_only: bool = False,
        keyword: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        newest_first: bool = True,
    ) -> list[JobRow]:
        stmt = select(JobRow)
        values = [s.value if isinstance(s, JobStatus) else str(s) for s in (statuses or [])]
        if values:
            stmt = stmt.where(JobRow.status.in_(values))
        if requested_version:
            stmt = stmt.where(JobRow.requested_version == normalize_version_request(requested_version))
        if worker_id:
            stmt = stmt.where(JobRow.worker_id == worker_id)
        if submitted_by:
            stmt = stmt.where(JobRow.submitted_by == submitted_by)
        if guest_only:
            stmt = stmt.where(JobRow.owner_user_id.is_(None))
        elif owner_user_id is not None:
            stmt = stmt.where(JobRow.owner_user_id == owner_user_id)
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(
                JobRow.id.like(like)
                | JobRow.label.like(like)
                | JobRow.submitted_by.like(like)
            )
        stmt = stmt.order_by(JobRow.created_at.desc() if newest_first else JobRow.created_at.asc())
        stmt = stmt.limit(max(1, int(limit))).offset(max(0, int(offset)))
        return list(session.scalars(stmt))

    def count(
        self,
        session: Session,
        *,
        statuses: Optional[Iterable[JobStatus | str]] = None,
        requested_version: Optional[str] = None,
        owner_user_id: Optional[str] = None,
        guest_only: bool = False,
        keyword: Optional[str] = None,
    ) -> int:
        stmt = select(func.count()).select_from(JobRow)
        values = [s.value if isinstance(s, JobStatus) else str(s) for s in (statuses or [])]
        if values:
            stmt = stmt.where(JobRow.status.in_(values))
        if requested_version:
            stmt = stmt.where(JobRow.requested_version == normalize_version_request(requested_version))
        if guest_only:
            stmt = stmt.where(JobRow.owner_user_id.is_(None))
        elif owner_user_id is not None:
            stmt = stmt.where(JobRow.owner_user_id == owner_user_id)
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(JobRow.id.like(like) | JobRow.label.like(like) | JobRow.submitted_by.like(like))
        return int(session.scalar(stmt) or 0)

    def counts_by_status(self, session: Session) -> dict[str, int]:
        stmt = select(JobRow.status, func.count()).group_by(JobRow.status)
        return {str(status): int(count) for status, count in session.execute(stmt)}

    def counts_by_version(self, session: Session) -> dict[str, dict[str, int]]:
        stmt = select(
            JobRow.requested_version, JobRow.status, func.count()
        ).group_by(JobRow.requested_version, JobRow.status)
        out: dict[str, dict[str, int]] = {}
        for version, status, count in session.execute(stmt):
            key = str(version or "any")
            out.setdefault(key, {})[str(status)] = int(count)
        return out

    # ---- 队列 -------------------------------------------------------
    def next_queued(
        self,
        session: Session,
        *,
        requested_version: Optional[str] = None,
        preferred_worker_id: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> list[JobRow]:
        """取队首若干排队任务：优先级高者先，同优先级按入队时间。"""
        stmt = select(JobRow).where(JobRow.status == JobStatus.QUEUED.value)
        if preferred_worker_id:
            stmt = stmt.where(JobRow.preferred_worker_id == preferred_worker_id)
        if requested_version:
            stmt = stmt.where(
                JobRow.requested_version == normalize_version_request(requested_version)
            )
        stmt = stmt.order_by(
            JobRow.priority.desc(), JobRow.enqueue_ms.asc(), JobRow.id.asc()
        ).offset(offset).limit(max(1, int(limit)))
        return list(session.scalars(stmt))

    def queue_positions(
        self, session: Session, *, preferred_worker_id: Optional[str] = None, requested_version: Optional[str] = None
    ) -> dict[str, int]:
        """每个排队任务的队列位置（1 = 下一个执行）。"""
        stmt = select(JobRow.id).where(JobRow.status == JobStatus.QUEUED.value)
        if preferred_worker_id:
            stmt = stmt.where(JobRow.preferred_worker_id == preferred_worker_id)
        if requested_version:
            stmt = stmt.where(
                JobRow.requested_version == normalize_version_request(requested_version)
            )
        stmt = stmt.order_by(JobRow.priority.desc(), JobRow.enqueue_ms.asc(), JobRow.id.asc())
        return {job_id: index for index, job_id in enumerate(session.scalars(stmt), start=1)}

    def waiting_seconds(self, session: Session, job_id: str) -> float:
        row = self.get(session, job_id)
        if row is None:
            return 0.0
        if row.status != JobStatus.QUEUED.value:
            return 0.0
        return max(0.0, (utcnow() - _aware(_to_dt(row.enqueue_ms))).total_seconds())

    def average_duration_seconds(
        self, session: Session, *, requested_version: Optional[str] = None
    ) -> Optional[float]:
        """该版本历史成功任务的平均耗时，用于「预计等待」估算。"""
        stmt = select(JobRow.started_at, JobRow.finished_at).where(
            JobRow.status == JobStatus.SUCCEEDED.value
        )
        if requested_version:
            stmt = stmt.where(
                JobRow.requested_version == normalize_version_request(requested_version)
            )
        stmt = stmt.limit(200)
        durations = [
            (_aware(_to_dt(finished)) - _aware(_to_dt(started))).total_seconds()
            for started, finished in session.execute(stmt)
            if started is not None and finished is not None
        ]
        durations = [d for d in durations if d >= 0]
        if not durations:
            return None
        return sum(durations) / len(durations)

    def stale_queued(self, session: Session, *, older_than_seconds: float) -> list[JobRow]:
        threshold = utcnow() - timedelta(seconds=max(1.0, older_than_seconds))
        stmt = select(JobRow).where(JobRow.status == JobStatus.QUEUED.value)
        rows = list(session.scalars(stmt))
        return [row for row in rows if _aware(_to_dt(row.created_at)) < threshold]

    # ---- 状态迁移（条件更新，跨库一致） --------------------------------
    def transition(
        self,
        session: Session,
        job_id: str,
        *,
        from_statuses: Sequence[JobStatus | str],
        to_status: JobStatus,
        worker_id: Optional[str] = None,
        step: Optional[str] = None,
        error: Optional[str] = None,
        note: str = "",
        clear_error: bool = False,
        cleanup_warning: Optional[str] = None,
        clear_cleanup_warning: bool = False,
    ) -> bool:
        """原子状态迁移；返回是否由本调用方完成迁移。

        非法跃迁（如 ``queued → running``）抛 :class:`JobStateError`——这是**代码缺陷**
        而不是用户可见的业务错误，应当尽早暴露而不是静默忽略。
        """
        sources = [s.value if isinstance(s, JobStatus) else str(s) for s in from_statuses]
        # 用 Core SELECT 读实际当前状态（绕过 ORM 身份映射缓存：同一会话内
        # 连续迁移时 ORM 对象可能是旧值）。按**实际源**校验领域跃迁，
        # 杜绝「任一源合法即放行」导致的非法跃迁（如 DISPATCHING→SUCCEEDED）。
        current = session.execute(
            select(JobRow.status).where(JobRow.id == job_id)
        ).scalar_one_or_none()
        if current is None or current not in sources:
            return False
        self._assert_legal([current], to_status)
        now = utcnow()
        values: dict = {"status": to_status.value, "updated_at": now}
        if to_status is JobStatus.QUEUED:
            # 重排队/手动重试必须清除取消意图，否则任务一跑完又被自动取消
            values["cancel_requested"] = False
        if step is not None:
            values["step"] = step
        if error is not None:
            values["error"] = error[:4000]
        if clear_error:
            values["error"] = None
        if cleanup_warning is not None:
            values["cleanup_warning"] = cleanup_warning[:4000]
        if clear_cleanup_warning:
            values["cleanup_warning"] = None
        if worker_id is not None:
            values["worker_id"] = worker_id
        if to_status is JobStatus.RUNNING and "started_at" not in values:
            values["started_at"] = now
        if to_status in (
            JobStatus.SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.CANCELED,
        ):
            values["finished_at"] = now

        stmt = update(JobRow).where(JobRow.id == job_id, JobRow.status == current).values(**values)
        result = session.execute(stmt)
        if result.rowcount:
            self.append_event(
                session, job_id, current,
                to_status.value, worker_id, note,
            )
            return True
        return False

    @staticmethod
    def _assert_legal(sources: list[str], to_status: JobStatus) -> None:
        """校验跃迁合法性（领域规则由 ``core.job`` 定义，此处只做执行前拦截）。"""
        for source in sources:
            try:
                current = JobStatus(source)
            except ValueError:
                continue
            if can_transition(current, to_status):
                return
        raise JobStateError(
            f"非法的任务状态跃迁: {'/'.join(sources)} → {to_status.value}"
        )

    def increment_attempt(self, session: Session, job_id: str) -> None:
        session.execute(
            update(JobRow)
            .where(JobRow.id == job_id)
            .values(attempt=JobRow.attempt + 1, updated_at=utcnow())
        )

    def bump_log_count(self, session: Session, job_id: str, delta: int) -> None:
        if delta <= 0:
            return
        session.execute(
            update(JobRow).where(JobRow.id == job_id).values(log_count=JobRow.log_count + delta)
        )

    def request_cancel(self, session: Session, job_id: str) -> bool:
        """用户点取消：排队中直接置 canceled，执行中置 canceling 等 worker 收尾。"""
        row = self.get(session, job_id)
        if row is None:
            return False
        if row.status == JobStatus.QUEUED.value:
            return self.transition(
                session,
                job_id,
                from_statuses=[JobStatus.QUEUED],
                to_status=JobStatus.CANCELED,
                note="用户取消（尚未开始）",
            )
        if row.status in (JobStatus.RUNNING.value, JobStatus.DISPATCHING.value):
            session.execute(
                update(JobRow).where(JobRow.id == job_id).values(cancel_requested=True)
            )
            if row.status == JobStatus.RUNNING.value:
                return self.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.RUNNING],
                    to_status=JobStatus.CANCELING,
                    note="用户请求取消，等待执行端确认",
                )
            return True
        return False

    def consume_cancel_flag(self, session: Session, job_id: str) -> bool:
        row = self.get(session, job_id)
        return bool(row and row.cancel_requested)

    # ---- 审计时间线 -------------------------------------------------
    def append_event(
        self,
        session: Session,
        job_id: str,
        from_status: str,
        to_status: str,
        worker_id: Optional[str] = None,
        note: str = "",
    ) -> JobEventRow:
        event = JobEventRow(
            job_id=job_id,
            ts=utcnow(),
            from_status=from_status or "",
            to_status=to_status or "",
            worker_id=worker_id,
            note=note or "",
        )
        session.add(event)
        session.flush()
        return event

    def events(self, session: Session, job_id: str, limit: int = 100) -> list[JobEventRow]:
        stmt = (
            select(JobEventRow)
            .where(JobEventRow.job_id == job_id)
            .order_by(JobEventRow.id.asc())
            .limit(max(1, limit))
        )
        return list(session.scalars(stmt))


def _aware(value: Optional[datetime]) -> datetime:
    if value is None:
        return utcnow()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _to_dt(value) -> Optional[datetime]:
    """``enqueue_ms``（毫秒）或 datetime 都接受。"""
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)