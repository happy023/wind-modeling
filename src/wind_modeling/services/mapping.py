"""ORM 行 → 领域对象 / API 字典的映射。

单独成模块，避免「序列化逻辑」在仓储、服务、API 三处各写一遍而漂移。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from ..core.job import JobStatus, JobStep
from ..core.worker import Worker, WorkerCapabilities, WorkerKind, WorkerStatus
from ..db.models import JobEventRow, JobFileRow, JobLogRow, JobRow, WorkerRow

__all__ = [
    "event_to_dict",
    "job_to_dict",
    "log_to_dict",
    "worker_to_dict",
    "worker_to_domain",
]


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def worker_to_domain(row: WorkerRow) -> Worker:
    """ORM 行 → 领域对象（调度器只认领域对象，不认 ORM）。"""
    return Worker(
        id=row.id,
        kind=WorkerKind(row.kind),
        label=row.label,
        status=WorkerStatus(row.status),
        capabilities=WorkerCapabilities.from_dict(
            {
                "wc_versions": row.wc_versions or (),
                "os": row.os_type,
                "wt_home": row.wt_home,
                "concurrency": row.concurrency,
                "jdk_version": getattr(row, "jdk_version", "") or "",
            }
        ),
        enabled=bool(row.enabled),
        current_job_id=row.current_job_id,
        last_heartbeat=row.last_heartbeat,
        stats=dict(row.stats or {}),
        secret_ref=row.secret_ref or "",
        created_at=row.created_at,
    )


def worker_to_dict(row: WorkerRow) -> dict:
    domain = worker_to_domain(row)
    return {
        **domain.to_dict(),
        "kind_label": {
            WorkerKind.SSH: "Hub 直连",
            WorkerKind.AGENT: "自建 Agent",
            WorkerKind.LOCAL: "本机工具包",
        }.get(domain.kind, domain.kind.value),
        "source_key": row.source_key,
        "note": row.note or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def log_to_dict(row: JobLogRow) -> dict:
    return {
        "seq": int(row.seq),
        "ts": _iso(row.ts),
        "level": row.level,
        "step": row.step,
        "message": row.message,
    }


def event_to_dict(row: JobEventRow) -> dict:
    return {
        "ts": _iso(row.ts),
        "from_status": row.from_status,
        "to_status": row.to_status,
        "worker_id": row.worker_id,
        "note": row.note,
    }


def job_to_dict(
    row: JobRow,
    *,
    files: Optional[list[JobFileRow]] = None,
    worker: Optional[WorkerRow] = None,
) -> dict:
    duration = None
    if row.started_at and row.finished_at:
        started, finished = row.started_at, row.finished_at
        if started.tzinfo is None and finished.tzinfo is None:
            duration = (finished - started).total_seconds()
    worker_name = ""
    if worker is not None:
        worker_name = (worker.label or worker.id).strip() or worker.id
    payload = {
        "id": row.id,
        "status": row.status,
        "step": row.step,
        "requested_version": row.requested_version,
        "requested_version_raw": row.requested_version_raw,
        "version_label": row.requested_version or "自动",
        "worker_id": row.worker_id,
        "worker_label": worker_name,
        "priority": row.priority,
        "owner_user_id": None if (row.owner_user_id or "").startswith("g:") else row.owner_user_id,
        "label": row.label or "",
        "submitted_by": row.submitted_by or "",
        "model_classes": list(row.model_classes or []),
        "file_count": row.file_count,
        "input_bytes": row.input_bytes,
        "source_encoding": getattr(row, "source_encoding", None) or "utf-8",
        "log_count": row.log_count,
        "error": row.error,
        "cleanup_warning": getattr(row, "cleanup_warning", None),
        "attempt": row.attempt,
        "cancel_requested": bool(row.cancel_requested),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "duration_seconds": duration,
    }
    if files is not None:
        payload["files"] = [
            {
                "role": item.role,
                "rel_path": item.rel_path,
                "size": item.size,
                "sha256": item.sha256,
            }
            for item in files
        ]
    return payload


def worker_label(row: JobRow) -> Optional[str]:
    """关系未加载时（detached 实例）退化为 worker_id。"""
    worker = row.worker
    if worker is None:
        return row.worker_id
    return (getattr(worker, "label", "") or getattr(worker, "id", "")) or row.worker_id


def status_label(status: str) -> str:
    return {
        JobStatus.QUEUED.value: "排队中",
        JobStatus.DISPATCHING.value: "调度中",
        JobStatus.RUNNING.value: "执行中",
        JobStatus.CANCELING.value: "取消中",
        JobStatus.CANCELED.value: "已取消",
        JobStatus.SUCCEEDED.value: "已完成",
        JobStatus.FAILED.value: "失败",
        JobStatus.LOST.value: "失联",
    }.get(status, status)


def step_label(step: str) -> str:
    return {
        JobStep.PENDING.value: "待开始",
        JobStep.PREPARE.value: "准备目录",
        JobStep.UPLOAD.value: "上传模型",
        JobStep.GENERATE.value: "生成代码",
        JobStep.COLLECT.value: "收集结果",
        JobStep.DONE.value: "已完成",
    }.get(step, step)