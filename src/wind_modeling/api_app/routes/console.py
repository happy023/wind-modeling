"""管理员安全策略和访问统计。"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictInt

from ...services import console_policy, visits
from ..deps import get_ctx, require_admin
from ..errors import http_error

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str
    changes: dict[str, StrictInt]


@router.get("/security")
def security(ctx=Depends(get_ctx), admin=Depends(require_admin)):
    return console_policy.snapshot(ctx)


@router.patch("/security")
def update(payload: Update, ctx=Depends(get_ctx), admin=Depends(require_admin)):
    try:
        return console_policy.save(ctx, admin, payload.revision, payload.changes)
    except ValueError as exc:
        raise http_error(409, str(exc), "invalid_policy") from exc


@router.get("/stats")
def stats(days: int = Query(7, ge=0, le=30), ctx=Depends(get_ctx), admin=Depends(require_admin)):
    return visits.report(ctx, days)


@router.get("/visitors")
def visitors(days: int = Query(7, ge=0, le=30), page: int = Query(1, ge=1, le=10000000),
             ctx=Depends(get_ctx), admin=Depends(require_admin)):
    return JSONResponse(visits.addresses(ctx.settings.data_dir, days, page),
                        headers={"Cache-Control": "private, no-store"})
