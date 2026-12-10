"""Agent 接入网关。

一个 Agent 节点 = 一个 WebSocket 会话 + 一个 ``workers`` 行（``kind=agent``）。
网关是**唯一**处理 Agent 协议的地方：

1. **配对**：``hello`` 带注册码 → 核销授权 → 建 worker 行 + 换发长期密钥；
   之后 ``hello`` 带 ``worker_key`` 直接认领会话；
2. **心跳**：``heartbeat`` → 刷新 ``last_heartbeat``（调度器据此判失联）；
3. **派发**：调度器交给 :meth:`submit` → 下发 ``job.assign``（带 HMAC 签名）；
4. **文件流**：拉上传件（``blob.get`` → 二进制帧）、收生成物（``blob.begin`` + 帧）；
5. **结果**：``job.result`` → 回调调度器；
6. **失联**：会话断开即置 offline，任务由调度器按重试策略转移。

安全约束：
- 消息里的 ``job_id`` 必须等于该会话当前持有的任务（防串台 / 越权取件）；
- 所有相对路径经 :func:`sanitize_rel_path` 清洗（防目录穿越）；
- 版本能力以注册码授权范围为准，**不接受 Agent 自称更高版本**；
- 配对成功时密钥只回传一次，之后 Agent 用它认领。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import WebSocket

from ..core.errors import PairingError
from ..core.ids import new_id
from ..core.job import JobStep
from ..core.worker import WorkerCapabilities, WorkerKind
from ..db import Database
from ..db.repositories import PairingRepository, WorkerRepository
from ..execution.backend import ExecutionTask
from ..execution.protocol import (
    BLOB_CHUNK_SIZE,
    MSG,
    make_frame,
    new_worker_key,
    parse_frame,
    sign_cancel,
    sign_cleanup,
    sign_job,
)
from ..services.uploads import UploadError, safe_join, sanitize_rel_path
from ..settings import Settings

__all__ = ["AgentGateway", "AgentSession"]

logger = logging.getLogger("wind_modeling.agent")


def _step_of(name: Any) -> JobStep:
    try:
        return JobStep(str(name))
    except (ValueError, TypeError):
        return JobStep.PREPARE


@dataclass
class AgentSession:
    """一个已鉴权的 Agent 连接。"""

    worker_id: str
    label: str
    websocket: WebSocket
    capabilities: WorkerCapabilities
    current_job_id: Optional[str] = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    #: 正在接收的二进制分片（Agent 回传生成物时才有）
    pending_blob: Optional[dict] = None
    #: 本任务已回传的结果字节数（配额用，派发新任务时清零）
    result_bytes: int = 0
    issued_key: str = ""  # 仅首次配对非空：需要回传给 Agent 保存
    replaced_by: Optional[str] = None  # 被同一节点的新会话顶替时记录
    closed: bool = False

    @property
    def busy(self) -> bool:
        return self.current_job_id is not None


class AgentGateway:
    """Agent 会话注册表 + 协议处理；同时实现 ``ExecutionBackend``（kind=agent）。"""

    kind = WorkerKind.AGENT.value

    def __init__(
        self,
        *,
        db: Database,
        registry,
        settings: Settings,
        callbacks,
        heartbeat_seconds: float = 15.0,
    ) -> None:
        self._db = db
        self._registry = registry
        self._settings = settings
        self._callbacks = callbacks
        self._heartbeat_seconds = max(5.0, float(heartbeat_seconds))
        self._sessions: dict[str, AgentSession] = {}
        self._lock = asyncio.Lock()
        self._cleanup_waits: dict[str, asyncio.Future] = {}
        self.workers = WorkerRepository()
        self.pairing = PairingRepository()

    # ================================================================
    # ExecutionBackend（调度器看到的接口）
    # ================================================================
    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return worker_kind == WorkerKind.AGENT.value

    async def submit(self, task: ExecutionTask) -> None:
        session = self._sessions.get(task.worker_id)
        if session is None or session.closed:
            # 节点在「被占用」与「发指令」之间掉线：这是**派发失败**（结果未知但任务没跑），
            # 直接判失败而不是标记失联——否则会与巡检的重排队互相打架。
            self._callbacks.on_log(
                task.job_id,
                "error",
                f"Agent「{task.worker_id[-6:]}」已断开，任务未能送达",
                "pending",
            )
            self._callbacks.on_finished(
                task.job_id, ok=False, error="Agent 未连接，任务未送达"
            )
            return

        session.current_job_id = task.job_id
        session.result_bytes = 0
        upload_dir = Path(task.upload_dir)
        files = [
            {
                "rel_path": path.relative_to(upload_dir).as_posix(),
                "size": path.stat().st_size,
            }
            for path in sorted(upload_dir.rglob("*"))
            if path.is_file()
        ]

        key = self._auth_key(task.worker_id)
        payload = {
            "job_id": task.job_id,
            "wc_version": task.wc_version,
            "model_classes": list(task.model_classes),
            "files": files,
            "label": task.label,
            "options": {
                # 注意：这里**不下发 Hub 的目录路径**——那是 Hub 侧的文件系统，
                # Agent 用自己的本地工作目录，只按 rel_path 传文件。
                "wt_home": session.capabilities.wt_home,
                "encoding": str((task.extra or {}).get("encoding") or "utf-8"),
                "cleanup_prefixes": list(
                    (task.extra or {}).get("cleanup_prefixes") or []
                ),
            },
        }
        # 签名覆盖全部业务字段（payload_sig），旧 sig 仅为兼容未升级 Agent 保留
        signature = (
            sign_job(key, task.job_id, payload=payload)
            if key
            else {"sig": "", "expires_at": 0}
        )

        await session.websocket.send_json(
            make_frame(MSG.JOB_ASSIGN, **payload, **signature)
        )
        self._callbacks.on_log(
            task.job_id, "info", f"已向 Agent「{session.label}」下发任务指令", "pending"
        )

    async def cancel(self, job_id: str) -> None:
        for session in self._sessions.values():
            if session.current_job_id == job_id:
                key = self._auth_key(session.worker_id)
                signature = sign_cancel(key, job_id) if key else {}
                await session.websocket.send_json(
                    make_frame(MSG.JOB_CANCEL, job_id=job_id, **signature)
                )
                return

    def is_running(self, job_id: str) -> bool:
        return any(s.current_job_id == job_id for s in self._sessions.values())

    def is_connected(self, worker_id: str) -> bool:
        session = self._sessions.get(worker_id)
        return bool(session and not session.closed)

    # ================================================================
    # 连接生命周期
    # ================================================================
    async def handle_connection(self, websocket: WebSocket) -> None:
        await websocket.accept()
        session: Optional[AgentSession] = None
        try:
            session = await self._handshake(websocket)
            if session is not None:
                await self._loop(session)
        except Exception as exc:  # 连接层异常一律按失联处理
            logger.warning("Agent 连接异常: %s", exc)
        finally:
            if session is not None:
                await self._teardown(session)
            with contextlib.suppress(Exception):
                await websocket.close()

    async def _handshake(self, websocket: WebSocket) -> Optional[AgentSession]:
        raw = await websocket.receive_text()
        try:
            frame = parse_frame(raw)
        except Exception as exc:
            await websocket.send_json(make_frame(MSG.ERROR, message=f"协议错误: {exc}", fatal=True))
            return None
        if frame.get("t") != MSG.HELLO:
            await websocket.send_json(make_frame(MSG.ERROR, message="首个消息必须是 hello", fatal=True))
            return None

        try:
            session = self._authorize(websocket, frame)
        except PairingError as exc:
            await websocket.send_json(make_frame(MSG.ERROR, message=str(exc), fatal=True))
            return None

        async with self._lock:
            previous = self._sessions.get(session.worker_id)
            if previous is not None and not previous.closed:
                # 同一节点重连（网络抖动）：顶掉旧会话，并**接管正在跑的任务**：
                # 任务归属与进行中的 blob 接收都转给新会话，结果经新连接可达。
                session.current_job_id = previous.current_job_id
                session.result_bytes = previous.result_bytes
                session.pending_blob = previous.pending_blob
                previous.pending_blob = None  # 移交所有权，避免旧会话析构误关
                previous.closed = True
                previous.replaced_by = session.worker_id
                with contextlib.suppress(Exception):
                    await previous.websocket.close()
            self._sessions[session.worker_id] = session

        payload = make_frame(
            MSG.WELCOME,
            worker_id=session.worker_id,
            label=session.label,
            heartbeat_seconds=self._heartbeat_seconds,
            protocol=1,
            # 首次配对才下发密钥；Agent 必须立刻保存到本地配置
            worker_key=session.issued_key,
        )
        await websocket.send_json(payload)
        logger.info("Agent 已接入: %s (%s)", session.label, session.worker_id)
        return session

    def _authorize(self, websocket: WebSocket, frame: dict) -> AgentSession:
        """鉴权：老节点用密钥，新节点用一次性注册码。"""
        agent = frame.get("agent") or {}
        caps_raw = frame.get("caps") or {}
        offered = WorkerCapabilities.from_dict(
            {
                "wc_versions": caps_raw.get("wc_versions") or ("*",),
                "os": caps_raw.get("os") or "linux",
                "wt_home": caps_raw.get("wt_home") or "",
                "concurrency": 1,  # Windchill 不支持并发
            }
        )
        label = str(agent.get("name") or "").strip()
        worker_key = str(frame.get("worker_key") or "")
        code = str(frame.get("code") or "")

        with self._db.write_session() as session:
            # ---- 老节点：长期密钥 ----
            if worker_key:
                row = self.workers.get_by_auth_key(session, worker_key)
                if row is None:
                    raise PairingError("密钥无效，请重新配对")
                if not row.enabled:
                    # 管理员停用是遏制手段：不得被自动重连静默撤销
                    raise PairingError("节点已被管理员停用，拒绝接入")
                row.status = "online"
                if label:
                    row.label = label
                known = WorkerCapabilities.from_dict(
                    {
                        "wc_versions": row.wc_versions or ("*",),
                        "os": row.os_type,
                        "wt_home": row.wt_home,
                        "concurrency": row.concurrency,
                    }
                )
                # 已授权的版本范围不被 Agent 自称覆盖
                caps = known if known.wc_versions != ("*",) else offered
                self.workers.heartbeat(session, row.id)
                return AgentSession(
                    worker_id=row.id, label=row.label, websocket=websocket, capabilities=caps
                )

            # ---- 新节点：注册码 ----
            if not code:
                raise PairingError("缺少注册码（code）或密钥（worker_key）")

            worker_id = new_id()
            pairing_row = self.pairing.consume(
                session,
                code=code,
                worker_id=worker_id,
                requested_versions=list(offered.wc_versions),
            )
            authorized = list(pairing_row.allowed_versions or [])
            caps = (
                WorkerCapabilities(
                    wc_versions=tuple(authorized),
                    os=offered.os,
                    wt_home=offered.wt_home,
                    concurrency=1,
                )
                if authorized
                else offered
            )
            row = self.workers.register_agent(
                session,
                worker_id=worker_id,
                label=label or f"agent-{worker_id[-6:]}",
                capabilities=caps,
                # 注册码明文只允许出现在创建响应里；note 会随公开接口泄漏，只留尾 4 位
                note=f"注册码 …{code[-4:]} 配对",
            )
            key = new_worker_key()
            self.workers.set_auth_key(session, worker_id, key)
            return AgentSession(
                worker_id=worker_id,
                label=row.label,
                websocket=websocket,
                capabilities=caps,
                issued_key=key,
            )

    # ================================================================
    # 消息循环
    # ================================================================
    async def _loop(self, session: AgentSession) -> None:
        while True:
            event = await session.websocket.receive()
            session.last_seen = datetime.now(timezone.utc)
            if event.get("type") == "websocket.disconnect":
                return
            if event.get("bytes") is not None:
                self._on_binary(session, event["bytes"])
                continue
            text = event.get("text")
            if not text:
                continue
            try:
                frame = parse_frame(text)
            except Exception as exc:
                await self._error(session, f"协议错误: {exc}")
                continue
            await self._on_frame(session, frame)

    async def _on_frame(self, session: AgentSession, frame: dict) -> None:
        kind = frame.get("t")
        job_id = frame.get("job_id")

        if kind == MSG.PING:
            await session.websocket.send_json(make_frame(MSG.PING, pong=True))
            return

        if kind == MSG.HEARTBEAT:
            self._registry.heartbeat(session.worker_id, stats=frame.get("stats") or None)
            return

        if kind == MSG.LOG:
            if not self._owns(session, job_id):
                await self._error(session, f"任务不属于本节点: {job_id}")
                return
            self._callbacks.on_log(
                str(job_id),
                str(frame.get("level") or "info"),
                str(frame.get("message") or ""),
                frame.get("step"),
            )
            return

        if kind == MSG.JOB_ACCEPTED:
            if self._owns(session, job_id):
                self._callbacks.on_step(str(job_id), _step_of(frame.get("step")))
            return

        if kind == MSG.JOB_RESULT:
            if not self._owns(session, job_id):
                await self._error(session, f"任务不属于本节点: {job_id}")
                return
            ok = bool(frame.get("ok"))
            session.current_job_id = None
            cleanup_warning = str(frame.get("cleanup_warning") or "").strip() or None
            self._callbacks.on_log(
                str(job_id),
                "success" if ok else "error",
                "Agent 报告：任务完成" if ok else f"Agent 报告：{frame.get('error') or '执行失败'}",
                frame.get("step"),
            )
            self._callbacks.on_finished(
                str(job_id),
                ok=ok,
                error=None if ok else str(frame.get("error") or "Agent 执行失败"),
                step=str(frame.get("step") or ""),
                cleanup_warning=cleanup_warning,
            )
            return

        if kind == MSG.CLEANUP_RESULT:
            request_id = str(frame.get("request_id") or "")
            fut = self._cleanup_waits.get(request_id)
            if fut is not None and not fut.done():
                fut.set_result(
                    {
                        "ok": bool(frame.get("ok")),
                        "skipped": bool(frame.get("skipped")),
                        "error": frame.get("error"),
                    }
                )
            return

        if kind == MSG.BLOB_GET:
            await self._on_blob_get(session, frame)
            return

        if kind == MSG.BLOB_BEGIN:
            await self._on_blob_begin(session, frame)
            return

        if kind == MSG.BLOB_END:
            self._on_blob_end(session, frame)
            return

        if kind == MSG.ERROR:
            # Agent 报告的错误（拒单原因等）：记录即可；任务状态由 job.result 收敛
            logger.warning(
                "Agent「%s」报告错误: %s", session.label, frame.get("message")
            )
            return

        await self._error(session, f"不支持的消息类型: {kind}")

    # ================================================================
    # 文件流
    # ================================================================
    async def _on_blob_get(self, session: AgentSession, frame: dict) -> None:
        """Agent 索取上传件：``blob.get`` → ``blob.begin`` + 二进制 + ``blob.end``。"""
        job_id = str(frame.get("job_id") or "")
        if not self._owns(session, job_id):
            await self._error(session, f"任务不属于本节点: {job_id}")
            return
        try:
            rel = sanitize_rel_path(str(frame.get("rel_path") or ""))
            path = safe_join(self._settings.job_upload_dir(job_id), rel)
        except UploadError as exc:
            await self._error(session, f"非法文件路径: {exc}")
            return
        if not path.is_file():
            await session.websocket.send_json(
                make_frame(MSG.BLOB_BEGIN, job_id=job_id, rel_path=rel, missing=True)
            )
            return

        await session.websocket.send_json(
            make_frame(
                MSG.BLOB_BEGIN,
                job_id=job_id,
                rel_path=rel,
                size=path.stat().st_size,
                kind="input",
            )
        )
        await _send_file(session, path)
        # 与接收方向对称：流结束后发 blob.end，Agent 据此关闭句柄
        await session.websocket.send_json(
            make_frame(MSG.BLOB_END, job_id=job_id, rel_path=rel, kind="input")
        )

    async def _on_blob_begin(self, session: AgentSession, frame: dict) -> None:
        """Agent 开始回传一个文件（生成物）。"""
        job_id = str(frame.get("job_id") or "")
        kind = str(frame.get("kind") or "result")
        if kind != "result":
            await self._error(session, f"不支持的上传类型: {kind}")
            return
        if not self._owns(session, job_id):
            await self._error(session, f"任务不属于本节点: {job_id}")
            return
        try:
            rel = sanitize_rel_path(str(frame.get("rel_path") or ""))
            target = safe_join(self._settings.job_result_dir(job_id), rel)
        except UploadError as exc:
            await self._error(session, f"非法结果路径: {exc}")
            return

        target.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(Exception):
            if session.pending_blob:
                session.pending_blob["handle"].close()
        session.pending_blob = {
            "path": target,
            "handle": open(target, "wb"),
            "rel_path": rel,
            "job_id": job_id,
            "written": 0,
            "overflow": False,
        }

    def _on_binary(self, session: AgentSession, chunk: bytes) -> None:
        pending = session.pending_blob
        if not pending or pending.get("overflow"):
            return
        # 回传方向同样受配额约束：单文件 + 单任务累计（防恶意/失控节点写满磁盘）
        written = int(pending.get("written") or 0) + len(chunk)
        total = session.result_bytes + len(chunk)
        if (
            written > int(self._settings.max_upload_bytes)
            or total > int(self._settings.max_job_bytes)
        ):
            pending["overflow"] = True
            with contextlib.suppress(Exception):
                pending["handle"].close()
            with contextlib.suppress(Exception):
                pending["path"].unlink(missing_ok=True)
            logger.warning(
                "Agent「%s」回传结果超出配额，已截断任务 %s",
                session.label, pending.get("job_id"),
            )
            return
        pending["written"] = written
        session.result_bytes = total
        try:
            pending["handle"].write(chunk)
        except Exception as exc:  # 磁盘满等
            logger.warning("写入结果文件失败: %s", exc)

    def _on_blob_end(self, session: AgentSession, frame: dict) -> None:
        pending = session.pending_blob
        session.pending_blob = None
        if not pending:
            return
        with contextlib.suppress(Exception):
            pending["handle"].close()
        # 归属以 blob.begin 时记录的 job_id 为准（帧内 job_id 不可信，防跨任务注入）
        job_id = str(pending.get("job_id") or "")
        if not self._owns(session, job_id):
            return
        if pending.get("overflow"):
            session.current_job_id = None
            self._callbacks.on_finished(
                job_id, ok=False, error="回传结果超出配额（单文件或任务总量超限）"
            )
            return
        size = pending["path"].stat().st_size if pending["path"].exists() else 0
        self._callbacks.on_log(
            job_id,
            "info",
            f"已收到结果文件 {pending['rel_path']}（{size} 字节）",
            "collect",
        )

    # ================================================================
    # 失联与状态
    # ================================================================
    async def _teardown(self, session: AgentSession) -> None:
        session.closed = True
        async with self._lock:
            if self._sessions.get(session.worker_id) is session:
                self._sessions.pop(session.worker_id, None)
        if getattr(session, "replaced_by", None):
            return  # 被新会话顶替，任务不算失联
        if session.current_job_id:
            # 任务结果未知：交给调度器判断重试 / 失败
            self._callbacks.on_lost(
                session.current_job_id, reason=f"Agent「{session.label}」连接断开"
            )
        self._registry.mark_offline(session.worker_id, reason="Agent 连接断开")
        logger.info("Agent 断开: %s", session.label)

    async def _error(self, session: AgentSession, message: str) -> None:
        with contextlib.suppress(Exception):
            await session.websocket.send_json(make_frame(MSG.ERROR, message=message))

    def _owns(self, session: AgentSession, job_id: Any) -> bool:
        return bool(job_id) and session.current_job_id == str(job_id)

    def _auth_key(self, worker_id: str) -> str:
        from ..db.models import WorkerRow

        with self._db.read_session() as session:
            row = session.get(WorkerRow, worker_id)
            return (row.auth_key if row else "") or ""

    # ---- 供 API 层查询 / 管理 -------------------------------------
    def online_agent_ids(self) -> list[str]:
        return [wid for wid, s in self._sessions.items() if not s.closed]

    def session_of(self, worker_id: str) -> Optional[AgentSession]:
        return self._sessions.get(worker_id)

    async def drop_session(self, worker_id: str) -> None:
        """管理端删除节点时踢掉连接；``replaced_by`` 让 teardown 跳过失联处理。"""
        session = self._sessions.get(worker_id)
        if session is None or session.closed:
            return
        session.replaced_by = worker_id
        session.closed = True
        with contextlib.suppress(Exception):
            await session.websocket.close()

    async def request_cleanup(
        self,
        worker_id: str,
        *,
        prefixes: list[str],
        request_id: str,
        timeout: float = 120.0,
    ) -> dict:
        """向 Agent 下发包前缀清理并等待结果。"""
        session = self._sessions.get(worker_id)
        if session is None or session.closed:
            return {"ok": False, "error": "Agent 未连接"}
        if session.current_job_id:
            return {"ok": False, "skipped": True, "error": "节点忙碌，已跳过"}

        key = self._auth_key(worker_id)
        signature = sign_cleanup(key, request_id) if key else {"sig": "", "expires_at": 0}
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._cleanup_waits[request_id] = fut
        try:
            await session.websocket.send_json(
                make_frame(
                    MSG.CLEANUP_ASSIGN,
                    request_id=request_id,
                    prefixes=list(prefixes),
                    **signature,
                )
            )
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "error": "清理超时"}
        finally:
            self._cleanup_waits.pop(request_id, None)


async def _send_file(session: AgentSession, path: Path, chunk_size: int = BLOB_CHUNK_SIZE) -> None:
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            await session.websocket.send_bytes(chunk)