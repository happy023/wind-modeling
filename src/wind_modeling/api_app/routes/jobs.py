"""任务接口：提交、查询、实时日志、队列、取消、重试、结果下载、删除。"""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import StreamingResponse

from ...core.encoding import EncodingError, detect_java_dir
from ...core.ids import new_id
from ...core.job import JobRequest
from ...services.admission import Admission, check_disk, upload_settings
from ...services.auth_service import USER_PRIORITY, GUEST_PRIORITY, Actor
from ...services.class_parser import extract_model_classes
from ...services.uploads import UploadError, store_uploads
from ..context import AppContext
from ..deps import get_actor, get_ctx, require_admin
from ..errors import http_error
from ..schemas import JobOut, QueueViewOut

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])

JAVA_SUFFIXES = (".java",)


def _require_job(ctx: AppContext, job_id: str, actor: Actor) -> dict:
    payload = ctx.jobs.ensure_accessible(job_id, actor)
    if payload is None:
        raise http_error(403, "无权查看该任务", "forbidden")
    return payload


@router.get("")
def list_jobs(
    status: Optional[str] = Query(None, description="逗号分隔：queued,running,succeeded…"),
    version: Optional[str] = Query(None, description="Windchill 版本"),
    q: Optional[str] = Query(None, description="按 ID / 备注 / 提交人搜索"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    statuses = [item.strip() for item in (status or "").split(",") if item.strip()]
    return ctx.jobs.list(
        actor=actor,
        statuses=statuses or None,
        requested_version=version,
        keyword=q,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=JobOut, status_code=201)
def create_job(
    request: Request,
    files: list[UploadFile] = File(...),
    requested_version: str = Form(""),
    preferred_worker_id: str = Form(""),
    label: str = Form(""),
    submitted_by: str = Form(""),
    priority: int = Form(0),  # 忽略客户端值，服务端按身份强制
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    check_disk(ctx.settings)
    pinned = preferred_worker_id.strip()
    if not pinned:
        raise http_error(400, "必须指定建模机", "worker_required")
    worker = ctx.registry.snapshot(pinned)
    if worker is None:
        raise http_error(400, "建模机不存在", "worker_not_found")
    if not ctx.settings.security.allows(worker, actor.role, actor.user_id):
        raise http_error(403, "无权使用该建模机", "worker_forbidden")
    job_id = new_id()
    try:
        stored = store_uploads(
            upload_settings(ctx.settings, actor.role),
            job_id,
            [(item.filename or "", item.file) for item in files if item.filename],
            allowed_suffixes=JAVA_SUFFIXES,
        )
    except UploadError as exc:
        raise http_error(400, str(exc), "upload_rejected") from exc

    upload_dir = ctx.settings.job_upload_dir(job_id)
    try:
        try:
            source_encoding = detect_java_dir(upload_dir)
        except EncodingError as exc:
            raise http_error(400, str(exc), "encoding_mismatch") from exc
        model_classes, warnings = extract_model_classes(upload_dir, encoding=source_encoding)
        if not model_classes:
            raise http_error(
                400,
                f"上传的 {len(stored)} 个文件里没有可建模的 Java 类"
                "（需要含 package 与 class 声明的 .java 源文件）",
                "no_model_classes",
            )

        owner_id = actor.user_id if actor.is_authenticated else actor.guest_owner
        forced_priority = USER_PRIORITY if actor.is_authenticated else GUEST_PRIORITY
        _ = priority  # 客户端传入无效

        payload = ctx.jobs.create(
            JobRequest(
                requested_version=requested_version,
                preferred_worker_id=pinned,
                model_classes=tuple(model_classes),
                file_names=tuple(item.rel_path for item in stored),
                label=label,
                submitted_by=submitted_by,
                owner_user_id=owner_id,
                priority=forced_priority,
                job_id=job_id,
                source_encoding=source_encoding,
            ),
            stored,
            admission=Admission(ctx.settings, request.client.host if request.client else "unknown"),
        )
    except Exception:
        shutil.rmtree(upload_dir, ignore_errors=True)
        raise
    for warning in warnings:
        ctx.logbus.submit(job_id, f"{warning['file']}: {warning['error']}", "warning", "pending")
    ctx.logbus.submit(
        job_id,
        f"已接收 {len(stored)} 个文件，识别到 {len(model_classes)} 个模型类"
        f"（源码编码 {source_encoding}），等待空闲建模机",
        "info",
        "pending",
    )
    return payload


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    job = _require_job(ctx, job_id, actor)
    return ctx.jobs.detail(job["id"])


@router.get("/{job_id}/logs")
def get_logs(
    job_id: str,
    since_seq: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    _require_job(ctx, job_id, actor)
    return {
        "job_id": job_id,
        "items": ctx.jobs.recent_logs(job_id, since_seq=since_seq, limit=limit),
    }


@router.get("/{job_id}/queue", response_model=QueueViewOut)
def get_queue(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    _require_job(ctx, job_id, actor)
    view = ctx.jobs.queue_view(job_id)
    return {
        "job_id": view.job_id,
        "position": view.position,
        "ahead": view.ahead,
        "waiting": view.waiting,
        "estimated_wait_seconds": view.estimated_wait_seconds,
        "reason": view.reason,
    }


@router.post("/{job_id}/cancel")
def cancel_job(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    _require_job(ctx, job_id, actor)
    return ctx.jobs.cancel(job_id)


@router.post("/{job_id}/retry")
def retry_job(
    request: Request,
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    _require_job(ctx, job_id, actor)
    return ctx.jobs.retry(
        job_id, max_attempts=ctx.settings.job_max_attempts,
        admission=Admission(ctx.settings, request.client.host if request.client else "unknown"),
    )


@router.delete("/{job_id}")
def delete_job(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    return ctx.jobs.delete_terminal(job_id, settings=ctx.settings)


@router.get("/{job_id}/results")
def list_results(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> dict:
    _require_job(ctx, job_id, actor)
    result_dir = ctx.settings.job_result_dir(job_id)
    items: list[dict] = []
    if result_dir.exists():
        for path in sorted(result_dir.rglob("*")):
            if path.is_file():
                items.append(
                    {
                        "rel_path": path.relative_to(result_dir).as_posix(),
                        "size": path.stat().st_size,
                    }
                )
    return {"job_id": job_id, "total": len(items), "items": items}


@router.get("/{job_id}/download")
def download_results(
    job_id: str,
    ctx: AppContext = Depends(get_ctx),
    actor: Actor = Depends(get_actor),
) -> StreamingResponse:
    _require_job(ctx, job_id, actor)
    result_dir = ctx.settings.job_result_dir(job_id)
    if not result_dir.exists() or not any(result_dir.rglob("*")):
        raise http_error(404, "该任务还没有可下载的结果", "no_results")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(result_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(result_dir).as_posix())
    payload = buffer.getvalue()
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="modeling_{job_id}.zip"',
            "Content-Length": str(len(payload)),
        },
    )
