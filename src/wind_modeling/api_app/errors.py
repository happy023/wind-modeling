"""领域异常 → HTTP 状态码的统一翻译。

前端只需要看 ``detail`` 就能给出可读提示；``code`` 便于前端做分支处理。
"""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from ..core.errors import (
    ConfigError,
    JobNotFound,
    JobStateError,
    PairingError,
    ProtocolError,
    WorkerNotFound,
    WorkerUnavailable,
)

_STATUS_BY_ERROR = {
    JobNotFound: 404,
    WorkerNotFound: 404,
    WorkerUnavailable: 409,
    JobStateError: 409,
    PairingError: 400,
    ProtocolError: 400,
    ConfigError: 500,
}

_CODE_BY_ERROR = {
    JobNotFound: "job_not_found",
    WorkerNotFound: "worker_not_found",
    WorkerUnavailable: "worker_unavailable",
    JobStateError: "job_state_error",
    PairingError: "pairing_error",
    ProtocolError: "protocol_error",
    ConfigError: "config_error",
}

logger = logging.getLogger("wind_modeling.api")


def status_for(exc: Exception) -> int:
    for error_type, status in _STATUS_BY_ERROR.items():
        if isinstance(exc, error_type):
            return status
    return 400


def code_for(exc: Exception) -> str:
    for error_type, code in _CODE_BY_ERROR.items():
        if isinstance(exc, error_type):
            return code
    return "bad_request"


async def domain_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    status = status_for(exc)
    if status >= 500:
        logger.exception("未预期的领域异常: %s", exc)
    return JSONResponse(
        status_code=status,
        content={"detail": str(exc) or exc.__class__.__name__, "code": code_for(exc)},
    )


def http_error(status: int, detail: str, code: str = "") -> HTTPException:
    """抛一个带机器可读 ``code`` 的 HTTP 错误（由 :func:`http_exception_handler` 输出）。"""
    headers = {"X-Error-Code": code} if code else None
    return HTTPException(status_code=status, detail=detail, headers=headers)


async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """统一 HTTP 错误体：``{"detail": ..., "code": ...}``（前端只认这两个字段）。"""
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    code = ""
    headers = getattr(exc, "headers", None) or {}
    raw = headers.get("x-error-code") or headers.get("X-Error-Code") or ""
    if raw:
        code = raw
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail, "code": code},
        headers={k: v for k, v in headers.items() if k.lower() != "x-error-code"} or None,
    )