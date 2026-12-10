"""管理员用户管理。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...services.auth_service import Actor, AuthError
from ..context import AppContext
from ..deps import get_ctx, require_admin
from ..errors import http_error

router = APIRouter(prefix="/api/v1/users", tags=["users"])


def _raise_auth(exc: AuthError) -> None:
    raise http_error(exc.status, exc.message, exc.code) from exc


class UserPatchBody(BaseModel):
    disabled: Optional[bool] = None
    role: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None


class ResetPasswordBody(BaseModel):
    new_password: str = Field(...)


@router.get("")
def list_users(
    actor: Actor = Depends(require_admin),
    ctx: AppContext = Depends(get_ctx),
) -> list[dict]:
    try:
        return ctx.auth.list_users(actor)
    except AuthError as exc:
        _raise_auth(exc)


@router.patch("/{user_id}")
def patch_user(
    user_id: str,
    payload: UserPatchBody,
    actor: Actor = Depends(require_admin),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    fields = payload.model_fields_set
    try:
        return ctx.auth.admin_update_user(
            actor,
            user_id,
            disabled=payload.disabled if "disabled" in fields else None,
            role=payload.role if "role" in fields else None,
            display_name=payload.display_name if "display_name" in fields else None,
            email=payload.email if "email" in fields else None,
            email_provided="email" in fields,
        )
    except AuthError as exc:
        _raise_auth(exc)


@router.post("/{user_id}/reset-password")
def reset_password(
    user_id: str,
    payload: ResetPasswordBody,
    actor: Actor = Depends(require_admin),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    try:
        return ctx.auth.reset_password(actor, user_id, new_password=payload.new_password)
    except AuthError as exc:
        _raise_auth(exc)
