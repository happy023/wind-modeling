"""系统信息与监控指标。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ...core.job import ACTIVE_STATUSES, JobStatus
from ...core.package_prefixes import PackagePrefixError
from ...db.repositories.site_settings import (
    DEFAULT_CONTACT,
    KEY_CONTACT_EMAIL,
    KEY_GITEE_URL,
    SiteSettingsRepository,
)
from ...services.auth_service import Actor
from ..context import AppContext
from ..deps import get_actor, get_ctx, require_admin
from ...services.admission import upload_settings
from ..errors import http_error
from ..schemas import (
    CleanupPrefixesIn,
    CleanupPrefixesOut,
    ContactIn,
    ContactOut,
    StatsOut,
    SystemInfoOut,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])

_CONTACT_KEYS = [KEY_CONTACT_EMAIL, KEY_GITEE_URL]


@router.get("/info", response_model=SystemInfoOut)
def info(actor: Actor = Depends(get_actor), ctx: AppContext = Depends(get_ctx)) -> dict:
    """平台配置（不含任何凭据）。"""
    from ... import __version__

    return {"version": __version__, **upload_settings(ctx.settings, actor.role).public_dict()}


@router.get("/contact", response_model=ContactOut)
def get_contact(ctx: AppContext = Depends(get_ctx)) -> dict:
    """站点公开联系信息（游客可读）。空串表示未配置（前端隐藏该项）。"""
    repo = SiteSettingsRepository()
    with ctx.db.read_session() as session:
        raw = repo.get_many(session, _CONTACT_KEYS)
    # 键缺失（未迁移）用默认；键存在但值为空 = 管理员主动清除
    return {
        KEY_CONTACT_EMAIL: (
            raw[KEY_CONTACT_EMAIL]
            if KEY_CONTACT_EMAIL in raw
            else DEFAULT_CONTACT[KEY_CONTACT_EMAIL]
        ),
        KEY_GITEE_URL: (
            raw[KEY_GITEE_URL] if KEY_GITEE_URL in raw else DEFAULT_CONTACT[KEY_GITEE_URL]
        ),
    }


@router.put("/contact", response_model=ContactOut)
def put_contact(
    body: ContactIn,
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    """管理员更新站点联系信息；空串表示清除该项。"""
    values = {
        KEY_CONTACT_EMAIL: (body.contact_email or "").strip(),
        KEY_GITEE_URL: (body.gitee_url or "").strip(),
    }
    with ctx.db.write_session() as session:
        SiteSettingsRepository().set_many(session, values)
    return values


@router.get("/cleanup-prefixes", response_model=CleanupPrefixesOut)
def get_cleanup_prefixes(
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    return {"prefixes": ctx.cleanup.get_prefixes()}


@router.put("/cleanup-prefixes", response_model=CleanupPrefixesOut)
def put_cleanup_prefixes(
    body: CleanupPrefixesIn,
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    try:
        prefixes = ctx.cleanup.set_prefixes(list(body.prefixes or []))
    except PackagePrefixError as exc:
        raise http_error(400, str(exc), "invalid_prefix") from exc
    return {"prefixes": prefixes}


@router.get("/health")
def health() -> dict:
    """存活探针：给反向代理 / K8s 用，不触碰数据库。"""
    return {"ok": True}


@router.get("/stats", response_model=StatsOut)
def stats(ctx: AppContext = Depends(get_ctx)) -> dict:
    """首页概览：队列深度、各版本在跑什么、在线节点。"""
    from ...db.repositories import JobRepository

    with ctx.db.read_session() as session:
        jobs = JobRepository()
        by_status = jobs.counts_by_status(session)
        by_version = jobs.counts_by_version(session)

    active = sum(by_status.get(status.value, 0) for status in ACTIVE_STATUSES)
    snapshot = ctx.scheduler.stats()
    return {
        "scheduler": snapshot,
        "jobs": by_status,
        "workers": snapshot.get("workers", {}),
        "worker_list": ctx.registry.list_workers(),
        "queue_depth": by_status.get(JobStatus.QUEUED.value, 0),
        "active": active,
        "by_version": by_version,
        "dropped_logs": ctx.logbus.dropped,
        "health": ctx.health.stats(),
    }