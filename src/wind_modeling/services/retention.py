"""仅清理纳入保留策略的终态任务，重试和清理共用接收锁。"""
import shutil
from datetime import timedelta

from sqlalchemy import and_, delete, or_, select

from ..db.base import utcnow
from ..db.models import AdmissionRow, JobRow, JobLogRow, JobFileRow
from .admission import audit, disk_state, serialize
from .job_service import _delete_rows


SOURCE, RESULT, LOG = 1, 2, 4


def _due(limits, now):
    checks = [JobRow.finished_at <= now - timedelta(hours=limits.record_hours)]
    for flag, hours in ((SOURCE, limits.source_hours), (RESULT, limits.result_hours),
                        (LOG, limits.log_hours)):
        checks.append(and_(JobRow.retention_done.op("&")(flag) == 0,
                           JobRow.finished_at <= now - timedelta(hours=hours)))
    return or_(*checks)


def _remove(folder):
    if folder.exists():
        shutil.rmtree(folder)


def sweep(db, settings, *, now=None):
    policy = settings.security
    now = now or utcnow()
    percent, blocked = disk_state(settings)
    if blocked or percent >= policy.disk_warn:
        audit.warning("disk_percent=%.1f paused=%s", percent, blocked)
    terminal = ("canceled", "failed", "succeeded")
    with db.write_session() as session:
        session.execute(delete(AdmissionRow).where(
            AdmissionRow.id != "guard",
            AdmissionRow.created_at < now - timedelta(days=policy.audit_days)))
        # 每个角色按最早到期项筛选，避免逐个扫描还在保留期内的任务。
        candidates = []
        for role in ("guest", "user", "admin"):
            limits = getattr(policy, role)
            candidates.extend(session.scalars(select(JobRow.id).where(
                JobRow.retention_role == role, JobRow.status.in_(terminal),
                _due(limits, now))))
    for job_id in candidates:
        try:
            with db.write_session() as session:
                serialize(session)
                row = session.get(JobRow, job_id)
                if not row or row.status not in terminal or not row.finished_at:
                    continue
                limits = getattr(policy, row.retention_role)
                age = (now - row.finished_at).total_seconds() / 3600
                expired = age >= limits.record_hours
                result = settings.job_result_dir(job_id)
                if expired or (not row.retention_done & SOURCE and age >= limits.source_hours):
                    _remove(settings.job_upload_dir(job_id))
                    # 工具包也会将原始源码拷贝到结果目录。
                    _remove(result / "src")
                    session.execute(delete(JobFileRow).where(
                        JobFileRow.job_id == job_id, JobFileRow.role == "input"))
                    row.retention_done |= SOURCE
                    audit.info("expired=source job=%s", job_id)
                if expired or (not row.retention_done & RESULT and age >= limits.result_hours):
                    _remove(result)
                    session.execute(delete(JobFileRow).where(
                        JobFileRow.job_id == job_id, JobFileRow.role == "output"))
                    row.retention_done |= RESULT
                    audit.info("expired=result job=%s", job_id)
                if expired:
                    _delete_rows(session, job_id)
                elif not row.retention_done & LOG and age >= limits.log_hours:
                    session.execute(delete(JobLogRow).where(JobLogRow.job_id == job_id))
                    row.log_count = 0
                    row.retention_done |= LOG
        except OSError:
            audit.exception("cleanup_failed job=%s", job_id)
    return blocked or percent >= policy.disk_clean
