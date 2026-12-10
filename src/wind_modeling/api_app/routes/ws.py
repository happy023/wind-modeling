"""WebSocket：任务日志实时推送 + 状态变化。

协议（前端视角）::

    连接：ws://host/api/v1/ws?job_id=<id>&since_seq=<n>

    ← {"type":"hello",  "job": {...}, "queue": {...}}   连接建立
    ← {"type":"backlog", "items": [ ... ]}               历史补发（since_seq 之后）
    ← {"type":"log",     "seq":12, "level":"info", ...}  实时日志
    ← {"type":"job",     "job": {...}, "queue": {...}}   状态/步骤/排队位置变化
    ← {"type":"ping"}                                    保活

    → {"action":"cancel"}                                取消任务
    → {"action":"refresh"}                               主动拉一次全量状态

设计要点：
- **先落库再推送**：日志由 LogBus 批量落库后才广播，客户端拿到 ``seq`` 即可断线续传；
- **状态用轮询**：每 1 秒读一次任务行（单行查询，成本可忽略），
  比在调度器里加推送总线更简单可靠；
- 断线由客户端指数退避重连，重连时带上已收到的最大 ``seq``，日志不丢、不重。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from ...core.job import JobStatus
from ..context import AppContext
from ..deps import actor_from_websocket

router = APIRouter(tags=["ws"])

POLL_INTERVAL = 1.0
PING_INTERVAL = 20.0


def _job_snapshot(ctx: AppContext, job_id: str, actor) -> Optional[dict]:
    try:
        accessible = ctx.jobs.ensure_accessible(job_id, actor)
        if accessible is None:
            return None
        job = ctx.jobs.detail(job_id)
    except Exception:
        return None
    payload: dict = {"job": job}
    try:
        view = ctx.jobs.queue_view(job_id)
        payload["queue"] = {
            "position": view.position,
            "ahead": view.ahead,
            "waiting": view.waiting,
            "estimated_wait_seconds": view.estimated_wait_seconds,
            "reason": view.reason,
        }
    except Exception:
        payload["queue"] = None
    return payload


@router.websocket("/api/v1/ws")
async def job_logs(websocket: WebSocket) -> None:
    ctx: AppContext = websocket.app.state.ctx
    actor = actor_from_websocket(websocket, ctx)
    job_id = websocket.query_params.get("job_id") or ""
    await websocket.accept()
    try:
        since_seq = max(0, int(websocket.query_params.get("since_seq") or 0))
    except (TypeError, ValueError):
        await websocket.send_text(
            json.dumps({"type": "error", "detail": "since_seq 非法"}, ensure_ascii=False)
        )
        await websocket.close(code=4000)
        return

    if not job_id or _job_snapshot(ctx, job_id, actor) is None:
        await websocket.send_text(
            json.dumps({"type": "error", "detail": "任务不存在或无权查看"}, ensure_ascii=False)
        )
        await websocket.close(code=4004)
        return

    subscription = ctx.logbus.subscribe(job_id)
    last_state: Optional[str] = None

    async def send(payload: dict) -> None:
        await websocket.send_text(json.dumps(payload, ensure_ascii=False))

    # 1) 握手 + 历史补发
    snapshot = _job_snapshot(ctx, job_id, actor)
    await send({"type": "hello", **(snapshot or {}), "last_seq": since_seq})
    for item in ctx.logbus.backlog(job_id, since_seq=since_seq):
        await send({"type": "backlog", **item})
    last_state = _state_key(snapshot)

    async def pump_logs() -> None:
        while True:
            message = await subscription.queue.get()
            await send({"type": "log", **message})

    async def pump_state() -> None:
        nonlocal last_state
        while True:
            await asyncio.sleep(POLL_INTERVAL)
            current = _job_snapshot(ctx, job_id, actor)
            if current is None:
                continue
            key = _state_key(current)
            if key != last_state:
                last_state = key
                await send({"type": "job", **current})

    async def pump_ping() -> None:
        while True:
            await asyncio.sleep(PING_INTERVAL)
            await send({"type": "ping"})

    async def pump_client() -> None:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            action = (message or {}).get("action")
            if action == "cancel":
                error_detail: Optional[str] = None
                try:
                    if ctx.jobs.ensure_accessible(job_id, actor) is not None:
                        ctx.jobs.cancel(job_id)
                    else:
                        error_detail = "任务不存在或无权操作"
                except Exception as exc:
                    # 不再静默吞掉：终态/DB 故障要回错误帧并留服务端痕迹
                    error_detail = str(exc)
                    logging.getLogger("wind_modeling.ws").warning(
                        "WS 取消任务 %s 失败: %s", job_id, exc
                    )
                if error_detail:
                    await send({"type": "error", "detail": f"取消失败: {error_detail}"})
                else:
                    await send({"type": "cancel_requested", **( _job_snapshot(ctx, job_id, actor) or {} )})
            elif action == "refresh":
                current = _job_snapshot(ctx, job_id, actor)
                await send({"type": "job", **(current or {})})

    async def safe(coro, label: str) -> None:
        """任何一路出错都只结束这一路；由外层 FIRST_COMPLETED 统一收尾。"""
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except (WebSocketDisconnect, RuntimeError):
            return
        except Exception as exc:  # pragma: no cover - 防御性
            with contextlib.suppress(Exception):
                await send({"type": "error", "detail": f"{label} 异常: {exc}"})

    pumps = [
        asyncio.create_task(safe(pump_logs(), "logs")),
        asyncio.create_task(safe(pump_state(), "state")),
        asyncio.create_task(safe(pump_ping(), "ping")),
        asyncio.create_task(safe(pump_client(), "client")),
    ]
    try:
        # 客户端断开时 pump_client 会结束，这里随之拆掉其余各路
        await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
    except (asyncio.CancelledError, WebSocketDisconnect):
        pass
    finally:
        for task in pumps:
            task.cancel()
        ctx.logbus.unsubscribe(subscription)


def _state_key(snapshot: Optional[dict]) -> str:
    if not snapshot or not snapshot.get("job"):
        return ""
    job = snapshot["job"]
    queue = snapshot.get("queue") or {}
    return "|".join(
        [
            str(job.get("status")),
            str(job.get("step")),
            str(job.get("worker_id")),
            str(queue.get("position")),
        ]
    )


def is_terminal(status: str) -> bool:
    return status in {
        JobStatus.SUCCEEDED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELED.value,
        JobStatus.LOST.value,
    }