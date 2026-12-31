"""FastAPI 应用装配。

启动顺序（lifespan）::

    ensure_dirs → 建库/迁移 → 同步 modeling.servers.yaml → 恢复崩溃残留任务
                → 启动 LogBus → 启动调度器
    关闭：停调度器 → 停 LogBus（落库余量）→ 关引擎
"""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Request
from starlette.background import BackgroundTask

from ..services.visits import record
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..services.auth_service import Actor
from ..settings import Settings, get_settings
from .guard import Ingress
from ..services.admission import Rejected, audit
from .context import AppContext, build_context
from .deps import require_admin
from .errors import (
    ConfigError,
    JobNotFound,
    JobStateError,
    PairingError,
    ProtocolError,
    WorkerNotFound,
    WorkerUnavailable,
    domain_error_handler,
    http_exception_handler,
)
from .routes import agent, auth, console as admin_console, jobs, system, users, workers, ws

__all__ = ["create_app"]

_DOMAIN_ERRORS = (
    JobNotFound,
    WorkerNotFound,
    WorkerUnavailable,
    JobStateError,
    PairingError,
    ProtocolError,
    ConfigError,
)

logger = logging.getLogger("wind_modeling")


def _configure_logging(settings: Settings) -> None:
    from ..services.logging_setup import setup_logging

    setup_logging(settings)


def create_app(
    settings: Optional[Settings] = None,
    *,
    ctx: Optional[AppContext] = None,
) -> FastAPI:
    settings = settings or get_settings()
    _configure_logging(settings)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        context = ctx or build_context(settings)
        app.state.ctx = context
        context.settings.ensure_dirs()
        sync = context.registry.sync_managed_servers(
            servers_file=str(context.settings.servers_file)
            if context.settings.servers_file
            else None
        )
        if not sync.get("ok"):
            logger.warning("建模机清单未加载：%s", sync.get("error"))
        else:
            logger.info(
                "已同步建模机清单：%s（新增 %s，更新 %s，停用 %s）",
                sync.get("config_path"),
                len(sync.get("created", [])),
                len(sync.get("updated", [])),
                len(sync.get("removed", [])),
            )
        recovered = context.registry.recover_on_startup()
        if recovered.get("lost"):
            logger.warning("重启恢复：%s 个任务状态未知，已标记失联", len(recovered["lost"]))
        seeded = context.auth.bootstrap_admins()
        if seeded:
            logger.info("已种子 admin：%s", ", ".join(seeded))
        await context.start_background()
        try:
            yield
        finally:
            await context.shutdown()

    # 公网部署：默认关闭匿名 OpenAPI；下方用管理员 Session 再挂受保护路由
    app = FastAPI(
        title="Windchill 拉模在线建模平台",
        description="多版本建模机选择、排队调度、实时日志、结果下载",
        version="0.2.0",
        lifespan=lifespan,
        root_path=settings.root_path,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.ctx = ctx  # 预置，供测试与 lifespan 之前的早期访问

    app.add_middleware(Ingress, policy=settings.security)

    @app.exception_handler(Rejected)
    async def rejected(_request, exc):
        audit.info("rejected=%s", exc.code)
        return JSONResponse({"detail": str(exc), "code": exc.code}, status_code=exc.status)

    for error_type in _DOMAIN_ERRORS:
        app.add_exception_handler(error_type, domain_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    app.include_router(admin_console.router)
    app.include_router(system.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(jobs.router)
    app.include_router(workers.router)
    app.include_router(agent.router)
    app.include_router(ws.router)

    @app.get("/api/openapi.json", include_in_schema=False)
    def openapi_json(_admin: Actor = Depends(require_admin)):
        return app.openapi()

    @app.get("/api/docs", include_in_schema=False)
    def swagger_ui(_admin: Actor = Depends(require_admin)):
        return get_swagger_ui_html(
            openapi_url="/api/openapi.json",
            title=f"{app.title} · API",
        )

    @app.get("/api/redoc", include_in_schema=False)
    def redoc_ui(_admin: Actor = Depends(require_admin)):
        return get_redoc_html(
            openapi_url="/api/openapi.json",
            title=f"{app.title} · ReDoc",
        )

    static_dir = Path(settings.static_dir)
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def _html(name: str, request: Request):
        entry = static_dir / name
        if entry.is_file():
            ip = request.client.host if request.client else "unknown"
            return FileResponse(entry, media_type="text/html; charset=utf-8",
                                background=BackgroundTask(record, settings.data_dir, ip))
        return HTMLResponse("<h1>静态资源缺失</h1>", status_code=500)

    @app.get("/", include_in_schema=False)
    async def landing(request: Request):
        """独立产品首页（与控制台分离）。"""
        return _html("landing.html", request)

    @app.get("/app", include_in_schema=False)
    @app.get("/app/", include_in_schema=False)
    async def console(request: Request):
        """控制台 SPA（侧栏工作台 / 任务 / 建模机等）。"""
        return _html("index.html", request)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> JSONResponse:
        return JSONResponse({}, status_code=204)

    return app