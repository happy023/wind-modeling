"""产物保留策略。

建模结果会越攒越多（每个任务几十 KB 到几 MB），必须自动清理。规则刻意保守：

- 只清理**已终结**且超过 ``result_retention_days`` 的任务；
- 排队 / 执行中的任务绝不碰；
- 数据库记录与磁盘目录一起删（文件先删，失败不影响 DB 一致性，下次再删）；
- ``result_retention_days = 0`` 表示不清理（调试环境常用）。

与调度器解耦：本模块不认识队列，只按时间与状态工作。
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from ..core.job import TERMINAL_STATUSES, JobStatus
from ..db import Database
from ..db.base import utcnow
from ..db.repositories import JobRepository
from ..settings import Settings

__all__ = ["RetentionService"]

logger = logging.getLogger("wind_modeling.retention")


class RetentionService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self.jobs = JobRepository()
        self.deleted_jobs = 0
        self.freed_bytes = 0
        self.last_run_at: Optional[datetime] = None

    def run_once(self, *, now: Optional[datetime] = None, retention_days: Optional[int] = None) -> dict:
        days = self._settings.result_retention_days if retention_days is None else retention_days
        moment = now or utcnow()
        self.last_run_at = moment
        self.deleted_jobs = 0
        self.freed_bytes = 0
        if days <= 0:
            return {"enabled": False, "deleted": 0, "freed_bytes": 0}

        threshold = moment - timedelta(days=days)
        removed: list[str] = []
        with self._db.read_session() as session:
            statuses = [status.value for status in TERMINAL_STATUSES]
            rows = self.jobs.list(session, statuses=statuses, limit=5000, newest_first=False)
            targets = [row for row in rows if _finished_at(row.finished_at, row.updated_at) < threshold]
            target_ids = [row.id for row in targets]

        for job_id in target_ids:
            # 先在写事务内**条件删行**（复查终态）：快照之后用户可能已重试
            # （终态→queued），无条件删会删掉活任务。rowcount=0 即跳过。
            with self._db.write_session() as session:
                deleted = self._delete_rows_if_terminal(session, job_id)
            if not deleted:
                continue
            # 行已删，文件 best-effort：失败不再回滚（避免半删除态报错），
            # 残留目录由孤儿清扫兜底
            freed = self._remove_files(job_id)
            if freed is None:
                logger.warning("任务 %s 记录已删，文件清理失败（可能被占用），留待孤儿清扫", job_id)
                removed.append(job_id)
                continue
            self.freed_bytes += freed
            removed.append(job_id)

        self._sweep_orphans(threshold)
        self.deleted_jobs = len(removed)
        if removed:
            logger.info("产物清理：删除 %s 个任务，释放 %.1f MB", len(removed), self.freed_bytes / 1048576)
        return {
            "enabled": True,
            "deleted": len(removed),
            "job_ids": removed,
            "freed_bytes": self.freed_bytes,
            "retention_days": days,
        }

    # ---- 内部 -------------------------------------------------------
    def _remove_files(self, job_id: str) -> Optional[int]:
        """删除上传件与结果目录，返回释放字节数；任一目录删不掉返回 ``None``。"""
        total = 0
        for directory in (
            self._settings.job_upload_dir(job_id),
            self._settings.job_result_dir(job_id),
        ):
            if not directory.exists():
                continue
            total += _dir_size(directory)
            try:
                shutil.rmtree(directory)
            except OSError as exc:
                logger.warning("清理目录失败 %s: %s", directory, exc)
                return None
        return total

    def _delete_rows(self, session, job_id: str) -> None:
        from ..db.models import JobFileRow, JobLogRow, JobEventRow, JobRow

        for model in (JobFileRow, JobLogRow, JobEventRow):
            session.query(model).filter(model.job_id == job_id).delete()
        session.query(JobRow).filter(JobRow.id == job_id).delete()

    def _delete_rows_if_terminal(self, session, job_id: str) -> bool:
        """条件删行：仅当任务仍处于终态才删（防与手动重试竞态）。"""
        from sqlalchemy import delete

        from ..db.models import JobFileRow, JobLogRow, JobEventRow, JobRow

        stmt = delete(JobRow).where(
            JobRow.id == job_id,
            JobRow.status.in_([status.value for status in TERMINAL_STATUSES]),
        )
        if not session.execute(stmt).rowcount:
            return False
        for model in (JobFileRow, JobLogRow, JobEventRow):
            session.execute(delete(model).where(model.job_id == job_id))
        return True

    def _sweep_orphans(self, threshold: datetime) -> int:
        """清扫孤儿目录：DB 已无对应任务且超龄的上传/结果目录。

        覆盖「行已删但文件清理失败」的残留，避免磁盘只涨不降。
        """
        swept = 0
        for base in (self._settings.uploads_dir, self._settings.results_dir):
            if not base.is_dir():
                continue
            for entry in base.iterdir():
                if not entry.is_dir():
                    continue
                try:
                    mtime = datetime.fromtimestamp(entry.stat().st_mtime, tz=timezone.utc)
                except OSError:
                    continue
                if mtime >= threshold:
                    continue
                with self._db.read_session() as session:
                    if self.jobs.get(session, entry.name) is not None:
                        continue
                shutil.rmtree(entry, ignore_errors=True)
                swept += 1
        if swept:
            logger.info("孤儿目录清扫：%s 个", swept)
        return swept

    def stats(self) -> dict:
        return {
            "enabled": self._settings.result_retention_days > 0,
            "retention_days": self._settings.result_retention_days,
            "deleted_total": self.deleted_jobs,
            "freed_bytes_total": self.freed_bytes,
            "last_run_at": self.last_run_at.isoformat() if self.last_run_at else None,
        }


def _finished_at(finished_at, updated_at) -> datetime:
    value = finished_at or updated_at or utcnow()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def _dir_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total