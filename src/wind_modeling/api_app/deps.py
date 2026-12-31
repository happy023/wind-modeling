"""FastAPI 依赖：应用上下文与当前身份。"""

from __future__ import annotations

import hashlib
import secrets

from typing import Iterator, Optional

from fastapi import Depends, Request, Response

from ..services.auth_service import SESSION_COOKIE, Actor
from .context import AppContext
from .errors import http_error

__all__ = [
    "get_ctx",
    "get_actor",
    "require_user",
    "require_admin",
    "set_session_cookie",
    "clear_session_cookie",
]


def get_ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def ctx_dependency(request: Request) -> Iterator[AppContext]:
    yield get_ctx(request)


def _guest(token: str) -> Actor:
    digest = hashlib.sha256(token.encode()).hexdigest()[:24]
    return Actor(role="guest", guest_owner="g:" + digest)


def get_actor(request: Request, response: Response, ctx: AppContext = Depends(get_ctx)) -> Actor:
    session_id = request.cookies.get(SESSION_COOKIE)
    actor = ctx.auth.resolve_session(session_id)
    if actor.is_authenticated:
        return actor
    token = request.cookies.get("wm_guest")
    if not token:
        token = secrets.token_urlsafe(32)
        response.set_cookie("wm_guest", token, httponly=True, samesite="lax",
                            secure=bool(ctx.settings.session_cookie_secure), max_age=30 * 86400)
    return _guest(token)


def require_user(actor: Actor = Depends(get_actor)) -> Actor:
    if not actor.is_authenticated:
        raise http_error(401, "需要登录", "unauthorized")
    return actor


def require_admin(actor: Actor = Depends(get_actor)) -> Actor:
    if not actor.is_admin:
        raise http_error(403, "需要管理员权限", "forbidden")
    return actor


def set_session_cookie(response: Response, ctx: AppContext, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        samesite="lax",
        secure=bool(ctx.settings.session_cookie_secure),
        max_age=int(ctx.settings.session_ttl_hours) * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def actor_from_websocket(websocket, ctx: AppContext) -> Actor:
    session_id: Optional[str] = websocket.cookies.get(SESSION_COOKIE)
    actor = ctx.auth.resolve_session(session_id)
    token = websocket.cookies.get("wm_guest")
    return actor if actor.is_authenticated or not token else _guest(token)
