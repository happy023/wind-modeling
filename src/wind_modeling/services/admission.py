"""任务接收和派发共享的数据库约束。"""
import hashlib
import logging
import shutil
import tempfile
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update

from ..core.ids import new_id
from ..db.base import utcnow
from ..db.models import AdmissionRow, JobRow, UserRow, WorkerRow
from ..settings import Settings

audit = logging.getLogger("wind_modeling.security")


class Rejected(Exception):
    def __init__(self, status, code, reason):
        super().__init__(reason)
        self.status = status
        self.code = code


def serialize(session):
    result = session.execute(update(AdmissionRow).where(
        AdmissionRow.id == "guard").values(created_at=utcnow()))
    if result.rowcount != 1:
        raise RuntimeError("配额锁未初始化")


def role_of(session, owner):
    if not owner or owner.startswith("g:"):
        return "guest"
    user = session.get(UserRow, owner)
    if user is None or user.disabled:
        return "disabled"
    return user.role


def can_dispatch(session, policy, job, worker):
    busy = JobRow.status.in_(("dispatching", "running", "canceling"))
    if session.scalar(select(func.count()).select_from(JobRow).where(busy)) >= policy.running_total:
        return False
    if not job.owner_user_id:  # 历史内部任务
        return True
    owner = job.owner_user_id
    role = role_of(session, owner)
    if role == "disabled" or not policy.allows(worker, role, owner):
        return False
    active = session.scalar(select(func.count()).select_from(JobRow).where(
        JobRow.owner_user_id == owner,
        JobRow.status.in_(("dispatching", "running", "canceling"))))
    return active < getattr(policy, role).running


def disk_state(settings):
    policy = settings.security
    usage = [shutil.disk_usage(path) for path in (settings.data_dir, tempfile.gettempdir())]
    percent = max(100 * u.used / u.total for u in usage)
    free = min(u.free for u in usage)
    blocked = percent >= policy.disk_stop or free < policy.min_free_mib * 1024**2
    return percent, blocked


def check_disk(settings):
    if disk_state(settings)[1]:
        raise Rejected(503, "disk_full", "磁盘空间不足，已暂停接收任务")


def upload_settings(settings, role):
    limits = getattr(settings.security, role)
    return settings.model_copy(update={
        "max_upload_files": min(settings.max_upload_files, limits.files),
        "max_upload_bytes": min(settings.max_upload_bytes, limits.file_kib * 1024),
        "max_job_bytes": min(settings.max_job_bytes, limits.total_kib * 1024),
    })


@dataclass(frozen=True)
class Admission:
    settings: Settings
    ip: str

    def accept(self, session, job_id, owner, worker_id, *, retry=False):
        policy = self.settings.security
        check_disk(self.settings)
        worker = session.get(WorkerRow, worker_id)
        if worker is None:
            raise Rejected(400, "worker_not_found", "指定建模机不存在")
        role = role_of(session, owner)
        if not owner or role == "disabled" or not policy.allows(worker, role, owner):
            raise Rejected(403, "worker_forbidden", "无权使用该建模机")
        limits = getattr(policy, role)
        if retry:
            folder = self.settings.job_upload_dir(job_id)
            if not folder.is_dir() or not any(p.is_file() and p.suffix.lower() == ".java" for p in folder.rglob("*")):
                raise Rejected(410, "source_expired", "源码已清理，请重新上传")
            files = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
            cap = upload_settings(self.settings, role)
            if (len(files) > cap.max_upload_files or max(files) > cap.max_upload_bytes
                    or sum(files) > cap.max_job_bytes):
                raise Rejected(413, "upload_rejected", "原任务超出当前上传限额")
        address = hashlib.sha256(self.ip.encode()).hexdigest()
        now = utcnow()
        for column, key, windows in (
            (AdmissionRow.address, address, [(60, policy.ip_minute), (86400, policy.ip_day)]),
            (AdmissionRow.owner, owner, [(60, limits.minute), (3600, limits.hour), (86400, limits.day)]),
        ):
            for seconds, maximum in windows:
                if not maximum:
                    continue
                start = now - timedelta(seconds=seconds)
                count = session.scalar(select(func.count()).select_from(AdmissionRow).where(
                    column == key, AdmissionRow.created_at > start))
                if count >= maximum:
                    raise Rejected(429, "quota_exceeded", f"最近 {seconds // 60} 分钟已达 {maximum} 次提交上限")
        queue = select(func.count()).select_from(JobRow).where(JobRow.status == "queued")
        if session.scalar(queue.where(JobRow.owner_user_id == owner)) >= limits.queued:
            raise Rejected(429, "owner_queue_full", "个人排队数量已达上限")
        if session.scalar(queue) >= policy.queue_total:
            raise Rejected(503, "queue_full", "平台队列已满")
        if session.scalar(queue.where(JobRow.preferred_worker_id == worker_id)) >= policy.queue_worker:
            raise Rejected(503, "worker_queue_full", "指定建模机队列已满")
        session.add(AdmissionRow(id=new_id(), job=job_id, owner=owner,
                                 address=address, created_at=now))
        return role
