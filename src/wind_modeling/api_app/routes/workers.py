"""建模机接口：列表、可用版本、启用停用、能力维护。

**凭据永远不出现在响应里**：密码只在 ``modeling.servers.yaml``（本地文件，
已 gitignore），Agent 节点的凭据在用户自己机器上。
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query

from ...core.errors import WorkerNotFound
from ...services.auth_service import Actor
from ..context import AppContext
from ..deps import get_actor, get_ctx, require_admin
from ..schemas import VersionOptionOut, WorkerOut

router = APIRouter(prefix="/api/v1/workers", tags=["workers"])


@router.get("", response_model=list[WorkerOut])
def list_workers(
    actor: Actor = Depends(get_actor),
    kind: Optional[str] = Query(None, description="ssh | agent | local"),
    ctx: AppContext = Depends(get_ctx),
) -> list[dict]:
    return ctx.registry.list_workers(kind=kind, visible=lambda w: ctx.settings.security.allows(w, actor.role, actor.user_id))


@router.get("/versions", response_model=list[VersionOptionOut])
def available_versions(actor: Actor = Depends(get_actor), ctx: AppContext = Depends(get_ctx)) -> list[dict]:
    """当前在线节点能提供的 Windchill 版本（工作台下拉框数据源）。"""
    return ctx.registry.available_versions(visible=lambda w: ctx.settings.security.allows(w, actor.role, actor.user_id))


@router.post("/cleanup-packages")
async def cleanup_packages(
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    """对所有在线空闲建模机执行包前缀目录清理（名单见站点配置）。"""
    return await ctx.cleanup.cleanup_online_workers()


@router.post("/{worker_id}/enabled")
async def set_enabled(
    worker_id: str,
    enabled: bool = Body(..., embed=True),
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    payload = ctx.registry.set_enabled(worker_id, enabled)
    if payload is None:
        from ..errors import http_error

        raise http_error(404, f"建模机不存在: {worker_id}", "worker_not_found")
    if not enabled and ctx.gateway is not None:
        # 停用即断开存量连接：否则 Agent 自动重连会绕过停用（密钥认领已拒绝停用节点）
        await ctx.gateway.drop_session(worker_id)
    return payload


@router.delete("/{worker_id}")
async def delete_worker(
    worker_id: str,
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    """从 workers 表删除节点。Hub 直连若仍在 yaml，下次 sync 会再出现。"""
    payload = ctx.registry.delete_worker(worker_id)
    if payload is None:
        raise WorkerNotFound(worker_id)
    if ctx.gateway is not None:
        await ctx.gateway.drop_session(worker_id)
    return {"ok": True, "worker": payload}


@router.post("/{worker_id}/capabilities")
def set_capabilities(
    worker_id: str,
    wc_versions: list[str] = Body(default_factory=list),
    os_type: str = Body("linux"),
    wt_home: str = Body(""),
    concurrency: int = Body(1),
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    payload = ctx.registry.update_capabilities(
        worker_id,
        wc_versions=wc_versions,
        os_type=os_type,
        wt_home=wt_home,
        concurrency=concurrency,
    )
    if payload is None:
        from ..errors import http_error

        raise http_error(404, f"建模机不存在: {worker_id}", "worker_not_found")
    return payload