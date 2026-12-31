"""任务用例：创建 / 查询 / 队列视图 / 取消 / 重试。

调度相关的状态变更（派发、开始、结束、失联）**不在这里**，由 ``scheduler``
统一执行——本模块只处理「用户意图」与「只读视图」，避免两处都能改状态。
"""

from __future__ import annotations

import logging
import math
import shutil
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..core.errors import JobNotFound, JobStateError
from ..core.job import TERMINAL_STATUSES, JobQueueView, JobRequest, JobStatus
from ..db import Database
from ..db.repositories import FileRepository, JobRepository, LogRepository
from .auth_service import Actor
from .admission import serialize
from .mapping import event_to_dict, job_to_dict, status_label, step_label
from .uploads import StoredFile

__all__ = ["JobService", "StoredFile"]


class JobService:
    def __init__(self, db: Database) -> None:
        self._db = db
        self.jobs = JobRepository()
        self.files = FileRepository()
        self.logs = LogRepository()

    # ---- 创建 -------------------------------------------------------
    def create(self, request: JobRequest, files: Sequence[StoredFile], *, admission=None) -> dict:
        pinned = (request.preferred_worker_id or "").strip()
        if not pinned:
            raise ValueError("必须指定建模机")
        with self._db.write_session() as session:
            if admission:
                serialize(session)
                role = admission.accept(session, request.job_id, request.owner_user_id, pinned)
            row = self.jobs.create(
                session,
                requested_version=request.requested_version,
                preferred_worker_id=pinned,
                model_classes=request.model_classes,
                file_count=len(files),
                input_bytes=sum(int(f.size) for f in files),
                label=request.label,
                submitted_by=request.submitted_by,
                owner_user_id=request.owner_user_id,
                priority=request.priority,
                job_id=request.job_id or None,
                source_encoding=request.source_encoding or "utf-8",
            )
            if admission:
                row.retention_role = role
            self.files.add_many(
                session,
                row.id,
                role="input",
                files=[(f.rel_path, f.size, f.sha256) for f in files],
            )
            job_id = row.id
        return self.detail(job_id)

    # ---- 查询 -------------------------------------------------------
    def get(self, job_id: str) -> dict:
        with self._db.read_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            return job_to_dict(row, worker=row.worker)

    def detail(self, job_id: str) -> dict:
        with self._db.read_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            payload = job_to_dict(
                row,
                files=self.files.list(session, job_id),
                worker=row.worker,
            )
            payload["events"] = [event_to_dict(item) for item in self.jobs.events(session, job_id)]
            payload["status_label"] = status_label(row.status)
            payload["step_label"] = step_label(row.step)
            return payload

    def list(
        self,
        *,
        actor: Optional[Actor] = None,
        statuses: Optional[Iterable[JobStatus | str]] = None,
        requested_version: Optional[str] = None,
        keyword: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        owner_user_id = None
        if actor is not None and not actor.is_admin:
            if actor.role == "guest":
                owner_user_id = actor.guest_owner or "g:invalid"
            else:
                owner_user_id = actor.user_id
        with self._db.read_session() as session:
            rows = self.jobs.list(
                session,
                statuses=statuses,
                requested_version=requested_version,
                owner_user_id=owner_user_id,
                keyword=keyword,
                limit=limit,
                offset=offset,
            )
            items = [job_to_dict(row, worker=row.worker) for row in rows]
            total = self.jobs.count(
                session,
                statuses=statuses,
                requested_version=requested_version,
                owner_user_id=owner_user_id,
                keyword=keyword,
            )
            return {"items": items, "total": total, "limit": limit, "offset": offset}

    def ensure_accessible(self, job_id: str, actor: Actor) -> Optional[dict]:
        """可读则返回任务；无权则返回 None（调用方转 403）；不存在抛 JobNotFound。"""
        with self._db.read_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            if not actor.can_see_job(row.owner_user_id):
                return None
            return job_to_dict(row, worker=row.worker)

    def delete_terminal(self, job_id: str, *, settings) -> dict:
        """硬删终态任务（DB + 磁盘）；调用方须已校验 admin。

        在写事务内复查终态，提交后再删除文件。失败时提示管理员手动处理。
        """
        with self._db.write_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            if row.status not in {s.value for s in TERMINAL_STATUSES}:
                raise JobStateError("只能删除已结束的任务，请先取消")
            _delete_rows(session, job_id)
        freed = _remove_files(settings, job_id)
        if freed is None:
            logging.getLogger("wind_modeling.jobs").warning(
                "任务 %s 记录已删，文件清理失败（可能被占用），请手动处理", job_id
            )
            return {
                "ok": True,
                "job_id": job_id,
                "freed_bytes": 0,
                "warning": "文件清理失败（可能被占用），请手动处理",
            }
        return {"ok": True, "job_id": job_id, "freed_bytes": freed}

    def recent_logs(self, job_id: str, *, since_seq: int = 0, limit: int = 1000) -> list[dict]:
        from .mapping import log_to_dict

        with self._db.read_session() as session:
            rows = self.logs.tail(session, job_id, since_seq=since_seq, limit=limit)
            return [log_to_dict(row) for row in rows]

    # ---- 队列视图 ---------------------------------------------------
    def queue_view(self, job_id: str) -> JobQueueView:
        with self._db.read_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            positions = self.jobs.queue_positions(
                session, preferred_worker_id=row.preferred_worker_id
            )
            position = positions.get(job_id, 0)
            ahead = max(0, position - 1)
            avg = self.jobs.average_duration_seconds(
                session, requested_version=row.requested_version
            )
            estimated = int(math.ceil(avg * position)) if avg and position else None
            if row.status != JobStatus.QUEUED.value:
                return JobQueueView(
                    job_id=job_id,
                    position=0,
                    ahead=0,
                    waiting=len(positions),
                    estimated_wait_seconds=0,
                    reason=f"当前状态：{status_label(row.status)}",
                )
            return JobQueueView(
                job_id=job_id,
                position=position or len(positions),
                ahead=ahead,
                waiting=len(positions),
                estimated_wait_seconds=estimated,
                reason="等待空闲建模机",
            )

    # ---- 用户意图 ---------------------------------------------------
    def cancel(self, job_id: str) -> dict:
        with self._db.write_session() as session:
            if self.jobs.get(session, job_id) is None:
                raise JobNotFound(job_id)
            ok = self.jobs.request_cancel(session, job_id)
            if not ok:
                raise JobStateError("该任务已结束，无法取消")
        return self.get(job_id)

    def retry(self, job_id: str, *, max_attempts: int = 0, admission=None) -> dict:
        """终态任务重新排队（失败 / 失联 / 成功 / 已取消；会清空错误信息）。

        ``max_attempts <= 0`` 表示**不限重试次数**（默认）。
        """
        from ..scheduler.scheduler import retryable

        retry_from = (
            JobStatus.FAILED,
            JobStatus.LOST,
            JobStatus.SUCCEEDED,
            JobStatus.CANCELED,
        )
        with self._db.write_session() as session:
            if admission:
                serialize(session)
            row = self.jobs.get(session, job_id)
            if row is None:
                raise JobNotFound(job_id)
            if row.status not in {s.value for s in retry_from}:
                raise JobStateError("只有已结束的任务可以重试")
            if not retryable(row.attempt, max_attempts):
                raise JobStateError(f"已达到最大尝试次数（{max_attempts}）")
            if admission:
                row.retention_done = 0
                row.retention_role = admission.accept(
                    session, job_id, row.owner_user_id, row.preferred_worker_id, retry=True)
            self.jobs.increment_attempt(session, job_id)
            ok = self.jobs.transition(
                session,
                job_id,
                from_statuses=list(retry_from),
                to_status=JobStatus.QUEUED,
                step="pending",
                clear_error=True,
                note="手动重试",
            )
            if ok:
                row = self.jobs.get(session, job_id)
                if row is not None:
                    row.worker_id = None
                    row.finished_at = None
                    row.started_at = None
            if not ok:
                raise JobStateError("任务状态已变化，请刷新后重试")
        return self.get(job_id)


def _remove_files(settings, job_id: str) -> Optional[int]:
    """删除上传件与结果目录，返回释放字节数；任一目录删不掉返回 ``None``。"""
    total = 0
    for directory in (
        settings.job_upload_dir(job_id),
        settings.job_result_dir(job_id),
    ):
        if not directory.exists():
            continue
        total += _dir_size(directory)
        try:
            shutil.rmtree(directory)
        except OSError as exc:
            logging.getLogger(__name__).warning("清理目录失败 %s: %s", directory, exc)
            return None
    return total


def _delete_rows(session, job_id: str) -> None:
    from ..db.models import JobFileRow, JobLogRow, JobEventRow, JobRow

    for model in (JobFileRow, JobLogRow, JobEventRow):
        session.query(model).filter(model.job_id == job_id).delete()
    session.query(JobRow).filter(JobRow.id == job_id).delete()


def _dir_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total