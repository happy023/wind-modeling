"""登录 / 登出 / 邀请注册 / 当前身份 / 用户中心。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, Request, Response
from pydantic import BaseModel, Field

from ...services.auth_service import SESSION_COOKIE, Actor, AuthError
from ..context import AppContext
from ..deps import (
    clear_session_cookie,
    get_actor,
    get_ctx,
    require_user,
    set_session_cookie,
)
from ..errors import http_error

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _raise_auth(exc: AuthError) -> None:
    raise http_error(exc.status, exc.message, exc.code) from exc


class MePatchBody(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None


class ChangePasswordBody(BaseModel):
    old_password: str = Field(...)
    new_password: str = Field(...)


@router.get("/me")
def me(
    actor: Actor = Depends(get_actor),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    return ctx.auth.me_profile(actor)


@router.patch("/me")
def patch_me(
    payload: MePatchBody,
    actor: Actor = Depends(require_user),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    try:
        return ctx.auth.update_me(
            actor,
            display_name=payload.display_name if "display_name" in payload.model_fields_set else None,
            email=payload.email if "email" in payload.model_fields_set else None,
            email_provided="email" in payload.model_fields_set,
        )
    except AuthError as exc:
        _raise_auth(exc)


@router.post("/change-password")
def change_password(
    response: Response,
    payload: ChangePasswordBody,
    actor: Actor = Depends(require_user),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    try:
        new_actor, session_id = ctx.auth.change_password(
            actor,
            old_password=payload.old_password,
            new_password=payload.new_password,
        )
    except AuthError as exc:
        _raise_auth(exc)
    set_session_cookie(response, ctx, session_id)
    return ctx.auth.me_profile(new_actor)


@router.post("/login")
def login(
    request: Request,
    response: Response,
    username: str = Body(..., embed=True),
    password: str = Body(..., embed=True),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    key = f"{_client_ip(request)}|{username.strip().lower()}"
    if not ctx.login_limiter.allow(key):
        raise http_error(429, "尝试过于频繁，请稍后再试", "rate_limited")
    try:
        actor, session_id = ctx.auth.login(username, password)
    except AuthError as exc:
        _raise_auth(exc)
    ctx.login_limiter.reset(key)
    set_session_cookie(response, ctx, session_id)
    return ctx.auth.me_profile(actor)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    ctx.auth.logout(request.cookies.get(SESSION_COOKIE))
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/register")
def register(
    request: Request,
    response: Response,
    code: str = Body(..., embed=True),
    username: str = Body(..., embed=True),
    password: str = Body(..., embed=True),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    if not ctx.register_limiter.allow(_client_ip(request)):
        raise http_error(429, "注册尝试过于频繁，请稍后再试", "rate_limited")
    try:
        actor = ctx.auth.register(code=code, username=username, password=password)
        _, session_id = ctx.auth.login(username, password)
    except AuthError as exc:
        _raise_auth(exc)
    set_session_cookie(response, ctx, session_id)
    return ctx.auth.me_profile(actor)


@router.post("/invite-codes", status_code=201)
def create_invite(
    max_uses: int = Body(1, embed=True),
    ttl_hours: int | None = Body(None, embed=True),
    actor: Actor = Depends(require_user),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    try:
        return ctx.auth.create_invite(actor, max_uses=max_uses, ttl_hours=ttl_hours)
    except AuthError as exc:
        _raise_auth(exc)


@router.get("/invite-codes")
def list_invites(
    actor: Actor = Depends(require_user),
    ctx: AppContext = Depends(get_ctx),
) -> list[dict]:
    try:
        return ctx.auth.list_invites(actor)
    except AuthError as exc:
        _raise_auth(exc)


@router.delete("/invite-codes/{code}")
def revoke_invite(
    code: str,
    actor: Actor = Depends(require_user),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    try:
        if not ctx.auth.revoke_invite(actor, code):
            raise http_error(404, f"邀请码不存在: {code}", "not_found")
    except AuthError as exc:
        _raise_auth(exc)
    return {"code": code, "revoked": True}
