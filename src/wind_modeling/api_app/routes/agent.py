"""Agent 接入接口：注册码管理 + 单文件分发 + Agent WebSocket 端点。

``WS /api/v1/agent/ws`` 是**用户自建建模机**的入口（不是浏览器用的）：
Agent 主动外连 Hub，因此不需要在建模机上开端口、不需要把 Windchill 凭据交给平台。
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Query, WebSocket
from fastapi.responses import FileResponse, Response

from ..context import AppContext
from ..deps import get_ctx, require_admin
from ..errors import http_error
from ..schemas import PairingCodeOut
from ...services.auth_service import Actor
from ...services.pairing_service import DEFAULT_MAX_USES, DEFAULT_TTL_SECONDS
from ...worker_agent.bundle import (
    AGENT_SDK_NAME,
    available_binaries,
    build_agent_sdk_zip,
    build_bundle_zip,
    normalize_agent_config,
    resolve_binary,
    resolve_sdk_zip,
    sdk_zip_with_config,
    write_agent_sdk_zip,
)

router = APIRouter(prefix="/api/v1", tags=["agent"])


# ---------------------------------------------------------------- #
# 注册码（管理员侧）
# ---------------------------------------------------------------- #
@router.post("/workers/pairing-codes", response_model=PairingCodeOut, status_code=201)
def create_pairing_code(
    label: str = Body("", embed=True),
    allowed_versions: list = Body(default_factory=list, embed=True),
    max_uses: int = Body(DEFAULT_MAX_USES, embed=True),
    ttl_seconds: float = Body(DEFAULT_TTL_SECONDS, embed=True),
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    """生成一次性注册码；明文只在这一次响应里出现，请立即复制。"""
    if max_uses < 1:
        raise http_error(400, "max_uses 至少为 1", "bad_request")
    if ttl_seconds < 60:
        raise http_error(400, "ttl_seconds 至少为 60 秒", "bad_request")
    return ctx.pairing.create(
        label=label,
        allowed_versions=allowed_versions,
        max_uses=max_uses,
        ttl_seconds=ttl_seconds,
    )


@router.get("/workers/pairing-codes")
def list_pairing_codes(
    limit: int = Query(50, ge=1, le=200),
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> list[dict]:
    return ctx.pairing.list(limit=limit)


@router.delete("/workers/pairing-codes/{code}")
def revoke_pairing_code(
    code: str,
    ctx: AppContext = Depends(get_ctx),
    _admin: Actor = Depends(require_admin),
) -> dict:
    if not ctx.pairing.revoke(code):
        raise http_error(404, f"注册码不存在: {code}", "not_found")
    return {"code": code, "revoked": True}


# ---------------------------------------------------------------- #
# Agent 单文件分发（建模机用户侧，无需 Python）
# ---------------------------------------------------------------- #
@router.get("/workers/agent-binary")
def agent_binary_status(ctx: AppContext = Depends(get_ctx)) -> dict:
    """查看 Hub 上是否已放置各平台 Agent 二进制。"""
    return available_binaries(ctx.settings.data_dir)


@router.get("/workers/agent-binary/file")
def download_agent_binary(
    platform: str = Query("windows"),
    ctx: AppContext = Depends(get_ctx),
) -> FileResponse:
    """下载 Agent 单文件（供 start.bat / start.sh 首次拉取）。"""
    key = (platform or "").strip().lower()
    if key not in ("windows", "linux"):
        raise http_error(400, "platform 仅支持 windows / linux", "bad_request")
    path = resolve_binary(ctx.settings.data_dir, key)
    if path is None:
        raise http_error(
            503,
            f"未找到 {key} 版 Agent。请在 Hub 执行 python scripts/prepare_agent_bins.py",
            "agent_binary_missing",
        )
    filename = "wm-worker.exe" if key == "windows" else "wm-worker"
    return FileResponse(
        path,
        filename=filename,
        media_type="application/octet-stream",
    )


@router.get("/workers/agent-sdk")
def download_agent_sdk(ctx: AppContext = Depends(get_ctx)) -> Response:
    """下载自编译源码包（Mac / Linux / Windows 本机 PyInstaller）。"""
    path = resolve_sdk_zip(ctx.settings.data_dir)
    if path is not None:
        return FileResponse(
            path,
            filename=AGENT_SDK_NAME,
            media_type="application/zip",
        )
    try:
        payload = build_agent_sdk_zip()
    except FileNotFoundError as exc:
        raise http_error(503, str(exc), "agent_sdk_missing") from exc
    # 源码树运行时顺手落盘，下次直接 FileResponse
    try:
        write_agent_sdk_zip(ctx.settings.data_dir)
    except Exception:
        pass
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{AGENT_SDK_NAME}"'},
    )


@router.post("/workers/agent-sdk")
def download_agent_sdk_with_config(
    hub_url: str = Body("", embed=True),
    code: str = Body("", embed=True),
    name: str = Body("", embed=True),
    wc_versions: list = Body(default_factory=list, embed=True),
    wt_home: str = Body("", embed=True),
    ssh: Optional[dict[str, Any]] = Body(None, embed=True),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    """自编译包 + 预填 config.json（接入向导「自行编译」）。"""
    config = normalize_agent_config(
        {
            "hub_url": hub_url,
            "pending_code": code,
            "name": name,
            "wc_versions": wc_versions,
            "wt_home": wt_home,
            "ssh": ssh or {},
        }
    )
    if not config["hub_url"] or not config["pending_code"] or not config["name"] or not config["wt_home"]:
        raise http_error(400, "请填写 hub_url、注册码、节点名称、WT_HOME", "bad_request")
    try:
        payload = sdk_zip_with_config(ctx.settings.data_dir, config)
    except FileNotFoundError as exc:
        raise http_error(
            503,
            str(exc) + "；请先 python scripts/prepare_agent_bins.py",
            "agent_sdk_missing",
        ) from exc
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{AGENT_SDK_NAME}"'},
    )


@router.post("/workers/agent-bundle")
def download_agent_bundle(
    platform: str = Body("windows", embed=True),
    hub_url: str = Body("", embed=True),
    code: str = Body("", embed=True),
    name: str = Body("", embed=True),
    wc_versions: list = Body(default_factory=list, embed=True),
    wt_home: str = Body("", embed=True),
    ssh: Optional[dict[str, Any]] = Body(None, embed=True),
    ctx: AppContext = Depends(get_ctx),
) -> Response:
    """下载 zip：Agent 单文件 + config.json + start 脚本。"""
    config = normalize_agent_config(
        {
            "hub_url": hub_url,
            "pending_code": code,
            "name": name,
            "wc_versions": wc_versions,
            "wt_home": wt_home,
            "ssh": ssh or {},
        }
    )
    if not config["hub_url"] or not config["pending_code"] or not config["name"] or not config["wt_home"]:
        raise http_error(400, "请填写 hub_url、注册码、节点名称、WT_HOME", "bad_request")
    try:
        payload, filename = build_bundle_zip(
            data_dir=ctx.settings.data_dir,
            platform=platform,
            config=config,
        )
    except ValueError as exc:
        raise http_error(400, str(exc), "bad_request") from exc
    except FileNotFoundError as exc:
        raise http_error(503, str(exc), "agent_binary_missing") from exc
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------- #
# Agent 连接（Agent 侧）
# ---------------------------------------------------------------- #
@router.websocket("/agent/ws")
async def agent_socket(websocket: WebSocket) -> None:
    """Agent 握手入口：首帧必须是 ``hello``（注册码或长期密钥）。

    建模机侧优先解压预置 zip 跑 start.bat，或源码自编译后 start。
    """
    ctx: AppContext = websocket.app.state.ctx
    gateway = getattr(ctx, "gateway", None)
    if gateway is None:
        await websocket.close(code=1011)
        return
    await gateway.handle_connection(websocket)
