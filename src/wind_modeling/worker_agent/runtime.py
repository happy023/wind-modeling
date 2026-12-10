"""Agent 侧运行时（在用户自己的建模机上跑）。

为什么要有这个模块：让 ``worker/wind_modeling_worker.py`` 保持成一个**极薄的启动脚本**，
把「连 Hub / 校验任务签名 / 收文件 / 跑四步流水线 / 回传结果」这些真正的逻辑放在包里，
与 Hub 共用同一套 ``execution.runner``，从而保证 Agent 节点与直连节点**执行行为完全一致**。

凭据不出本机：SSH 用户名/密码、WT_HOME 都在 Agent 的本地配置文件里，
平台只看到日志与结果文件。

线程模型：四步流水线是同步阻塞的（paramiko），用 ``asyncio.to_thread`` 丢到线程里跑；
日志回调发生在那个线程里，因此先写进 ``queue.SimpleQueue``，再由协程
``_log_pump`` 统一 await 地发到 WebSocket——线程与事件循环之间不直接通信。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..core.encoding import EncodingError, detect_java_dir, normalize_encoding
from ..core.package_prefixes import PackagePrefixError, normalize_package_prefixes
from ..session import ModelingSession, cleanup_packages
from ..execution.protocol import (
    MSG,
    make_frame,
    parse_frame,
    verify_cancel,
    verify_cleanup,
    verify_job,
    verify_job_payload,
)
from ..execution.runner import CancelToken, ModelingRunner, RunRequest, RunResult
from ..services.uploads import UploadError, safe_join, sanitize_rel_path

__all__ = [
    "AgentConfig",
    "AgentRuntime",
    "default_config_path",
    "load_config",
    "save_config",
]

logger = logging.getLogger("wind_modeling.agent.client")

DEFAULT_CONFIG_DIR = Path.home() / ".wind-modeling-worker"


# ── 本地配置 ─────────────────────────────────────────────────────
@dataclass
class AgentConfig:
    """Agent 本地配置（明文保存，只在本机）。"""

    hub_url: str = ""  # ws://host:port/api/v1/agent/ws
    worker_key: str = ""  # 首次配对后由 Hub 下发，长期保存
    pending_code: str = ""  # 首次接入用的一次性注册码（配对成功后清空）
    name: str = ""  # 节点显示名
    wc_versions: list = field(default_factory=lambda: ["*"])  # 本机能提供的 WC 版本
    wt_home: str = ""  # 本机 Windchill 安装目录
    ssh: dict = field(default_factory=dict)  # {host, user, password, port, os, timeout}
    work_dir: str = ""  # 本地任务工作目录（默认 ~/.wind-modeling-worker/jobs）
    keep_history_days: int = 3
    max_result_bytes: int = 32 * 1024 * 1024

    @property
    def work_root(self) -> Path:
        if self.work_dir:
            return Path(self.work_dir).expanduser()
        return DEFAULT_CONFIG_DIR / "jobs"

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> list:
        """返回配置问题清单（空列表 = 可用）。"""
        problems = []
        if not self.hub_url:
            problems.append("hub_url 未配置")
        if not (self.worker_key or self.pending_code):
            problems.append("既没有 worker_key 也没有待用注册码（pending_code）")
        if not self.wt_home:
            problems.append("wt_home 未配置（本机 Windchill 安装目录）")
        ssh = self.ssh or {}
        for key in ("host", "user"):
            if not ssh.get(key):
                problems.append(f"ssh.{key} 未配置")
        return problems


def default_config_path() -> Path:
    return Path(os.environ.get("WIND_MODELING_WORKER_CONFIG") or (DEFAULT_CONFIG_DIR / "config.json"))


def load_config(path: Optional[Path] = None) -> AgentConfig:
    target = Path(path) if path else default_config_path()
    if not target.is_file():
        return AgentConfig()
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    known = set(AgentConfig.__dataclass_fields__)
    return AgentConfig(**{k: v for k, v in data.items() if k in known})


def save_config(config: AgentConfig, path: Optional[Path] = None) -> Path:
    target = Path(path) if path else default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    with contextlib.suppress(Exception):
        os.chmod(target, 0o600)  # POSIX 上收紧为仅属主可读写
    if os.name == "nt":
        # Windows 的 chmod 只影响只读位，不收紧 ACL；用 icacls 去掉继承、
        # 仅授予当前用户完全控制（best-effort，失败不阻断配对）。
        with contextlib.suppress(Exception):
            user = os.environ.get("USERNAME") or ""
            if user:
                subprocess.run(
                    ["icacls", str(target), "/inheritance:r", "/grant:r", f"{user}:F"],
                    capture_output=True,
                    timeout=10,
                )
    return target


# ── 运行时 ───────────────────────────────────────────────────────
class AgentRuntime:
    """Agent 主循环：连接 → 配对/认领 → 心跳 → 执行任务 → 回传结果。"""

    def __init__(
        self,
        config: AgentConfig,
        *,
        websocket_factory=None,
        config_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.config_path = Path(config_path) if config_path else default_config_path()
        self._ws_factory = websocket_factory or self._default_ws_factory
        self.worker_id = ""
        self.current_job: Optional[str] = None
        self.cancel_token: Optional[CancelToken] = None
        self._heartbeat_seconds = 15.0
        self._running = True
        # 日志/事件投递：纯 asyncio.Queue（可取消、无线程泄漏）。
        # 工作线程经 call_soon_threadsafe 投递；断线期间保留，重连后继续发送。
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._outbox: Optional[asyncio.Queue] = None
        self._active_socket: Any = None
        self._receiving: Optional[dict] = None
        self._input_waits: dict[str, asyncio.Future] = {}
        self._job_task: Optional[asyncio.Task] = None
        self._tasks: set[asyncio.Task] = set()  # 强引用，防任务被 GC 中途消失
        self._cleanup_busy = False
        # 防重放：最近已执行的 job_id（本地持久化，重启后仍记得）
        self._executed: deque[str] = deque(maxlen=500)
        self._load_executed()

    # -- 防重放缓存 ----------------------------------------------------
    @property
    def _executed_path(self) -> Path:
        return self.config_path.parent / "executed_jobs.json"

    def _load_executed(self) -> None:
        with contextlib.suppress(Exception):
            data = json.loads(self._executed_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self._executed.extend(str(x) for x in data[-500:])

    def _remember_executed(self, job_id: str) -> None:
        self._executed.append(job_id)
        with contextlib.suppress(Exception):
            self._executed_path.parent.mkdir(parents=True, exist_ok=True)
            self._executed_path.write_text(
                json.dumps(list(self._executed)), encoding="utf-8"
            )

    def _spawn(self, coro, *, name: str) -> asyncio.Task:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # -- 连接 --------------------------------------------------------
    def _default_ws_factory(self, url: str):
        """返回 websockets 的异步上下文管理器（勿 async：``async with factory(url)``）。"""
        from websockets.asyncio.client import connect  # websockets >= 12

        return connect(url, max_size=None, ping_interval=20, ping_timeout=20)

    async def run(self) -> None:
        """带指数退避的连接循环（永不退出，直到进程被停）。"""
        self._loop = asyncio.get_running_loop()
        self._outbox = asyncio.Queue()
        retry = 0
        while self._running:
            try:
                await self._session()
                retry = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("连接中断：%s", exc)
            if not self._running:
                break
            delay = min(2 ** retry, 30)
            retry += 1
            await asyncio.sleep(delay)

    async def _session(self) -> None:
        logger.info("正在连接 %s", self.config.hub_url)
        async with self._ws_factory(self.config.hub_url) as socket:
            await self._hello(socket)
            logger.info("已接入平台，节点 id=%s", self.worker_id)
            self._active_socket = socket
            pumps = [
                asyncio.create_task(self._heartbeat_loop(socket)),
                asyncio.create_task(self._outbox_pump(socket)),
            ]
            try:
                async for message in socket:
                    if isinstance(message, (bytes, bytearray)):
                        self._on_binary(bytes(message))
                        continue
                    try:
                        frame = parse_frame(message)
                    except Exception as exc:
                        logger.warning("忽略非法帧: %s", exc)
                        continue
                    await self._on_frame(socket, frame)
            finally:
                self._active_socket = None
                for task in pumps:
                    task.cancel()
                for task in pumps:
                    with contextlib.suppress(Exception):
                        await task
        # 注意：不清 current_job——在跑任务的归属由 _job_task 的 finally 收敛；
        # 重连后结果经新连接补发（Hub 侧新会话已接管任务归属）。

    async def _hello(self, socket) -> None:
        ssh = self.config.ssh or {}
        credentials: dict = (
            {"worker_key": self.config.worker_key}
            if self.config.worker_key
            else {"code": self.config.pending_code}
        )
        await socket.send(
            json.dumps(
                make_frame(
                    MSG.HELLO,
                    agent={
                        "name": self.config.name or os.environ.get("COMPUTERNAME") or "agent",
                        "version": 1,
                        "platform": os.name,
                    },
                    caps={
                        "wc_versions": list(self.config.wc_versions),
                        "os": str(ssh.get("os") or "").strip() or ("windows" if os.name == "nt" else "linux"),
                        "wt_home": self.config.wt_home,
                        "concurrency": 1,
                    },
                    **credentials,
                ),
                ensure_ascii=False,
            )
        )

        frame = parse_frame(await asyncio.wait_for(socket.recv(), timeout=20))
        if frame.get("t") == MSG.ERROR:
            raise RuntimeError(str(frame.get("message") or "握手被拒绝"))
        if frame.get("t") != MSG.WELCOME:
            raise RuntimeError(f"期望 welcome，实际收到 {frame.get('t')}")

        self.worker_id = str(frame.get("worker_id") or "")
        self._heartbeat_seconds = float(frame.get("heartbeat_seconds") or 15)
        issued = str(frame.get("worker_key") or "")
        if issued and issued != self.config.worker_key:
            self.config.worker_key = issued
            self.config.pending_code = ""
            save_config(self.config, self.config_path)
            logger.info("配对成功，长期密钥已保存到 %s", self.config_path)

    async def _heartbeat_loop(self, socket) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_seconds)
            with contextlib.suppress(Exception):
                await socket.send(
                    json.dumps(
                        make_frame(
                            MSG.HEARTBEAT,
                            job_id=self.current_job,
                            stats={"pid": os.getpid(), "platform": os.name},
                        ),
                        ensure_ascii=False,
                    )
                )

    async def _outbox_pump(self, socket) -> None:
        """把工作线程里产生的日志/步骤变化统一发到 WebSocket。

        纯 asyncio.Queue.get：取消即回收，无 to_thread 阻塞线程泄漏；
        发送失败（连接已死）把消息放回队列，重连后的新 pump 继续投递。
        """
        assert self._outbox is not None
        while True:
            kind, payload = await self._outbox.get()
            frame = make_frame(kind, **payload)
            try:
                await socket.send(json.dumps(frame, ensure_ascii=False))
            except Exception:
                self._outbox.put_nowait((kind, payload))
                return

    async def _send_json(self, frame: dict, *, timeout: float = 300.0) -> None:
        """控制帧发送：断线时等待重连（新 socket）再发，超时抛错。"""
        data = json.dumps(frame, ensure_ascii=False)
        deadline = time.monotonic() + timeout
        while True:
            socket = self._active_socket
            if socket is not None:
                try:
                    await socket.send(data)
                    return
                except Exception:
                    pass  # 连接已死，等重连
            if time.monotonic() >= deadline:
                raise RuntimeError("与 Hub 的连接中断，消息未能送达（等待重连超时）")
            await asyncio.sleep(0.5)

    async def _send_bytes(self, chunk: bytes, *, timeout: float = 300.0) -> None:
        """二进制帧发送：与 _send_json 相同的断线等待语义。"""
        deadline = time.monotonic() + timeout
        while True:
            socket = self._active_socket
            if socket is not None:
                try:
                    await socket.send(chunk)
                    return
                except Exception:
                    pass
            if time.monotonic() >= deadline:
                raise RuntimeError("与 Hub 的连接中断，文件未能送达（等待重连超时）")
            await asyncio.sleep(0.5)

    # -- 消息 --------------------------------------------------------
    async def _on_frame(self, socket, frame: dict) -> None:
        kind = frame.get("t")
        if kind in (MSG.PING, MSG.WELCOME):
            return
        if kind == MSG.ERROR:
            logger.warning("平台返回错误: %s", frame.get("message"))
            return
        if kind == MSG.JOB_CANCEL:
            job_id = str(frame.get("job_id"))
            if job_id == self.current_job and self.cancel_token:
                sig = str(frame.get("sig") or "")
                if sig and not verify_cancel(
                    self.config.worker_key, job_id, sig, int(frame.get("expires_at") or 0)
                ):
                    logger.warning("取消指令签名无效，忽略")
                    return
                logger.info("收到取消指令")
                self.cancel_token.cancel()
            return
        if kind == MSG.JOB_ASSIGN:
            # 必须丢到后台任务：收 blob 要靠本循环继续转，不能在这里阻塞。
            # 忙/重复/签名问题一律在 _on_job_assign 内回 job.result(ok=False)，
            # 不再静默忽略（否则 Hub 侧占位悬挂到宽限超时）。
            self._job_task = self._spawn(
                self._on_job_assign(socket, frame),
                name=f"wm-job-{frame.get('job_id') or '?'}",
            )
            return
        if kind == MSG.CLEANUP_ASSIGN:
            self._spawn(
                self._on_cleanup_assign(socket, frame),
                name=f"wm-cleanup-{frame.get('request_id') or '?'}",
            )
            return
        if kind == MSG.BLOB_BEGIN:
            await self._on_blob_begin(socket, frame)
            return
        if kind == MSG.BLOB_END:
            self._on_blob_end()
            return

    def _finish_input_wait(self, rel: str) -> None:
        fut = self._input_waits.get(rel)
        if fut is not None and not fut.done():
            fut.set_result(None)

    async def _on_blob_begin(self, socket, frame: dict) -> None:
        job_id = str(frame.get("job_id") or "")
        rel = str(frame.get("rel_path") or "")
        if frame.get("missing"):
            self._emit_log(job_id, "warning", f"平台缺少上传文件：{rel}")
            self._finish_input_wait(rel)
            with contextlib.suppress(Exception):
                await self._send_json(
                    make_frame(MSG.BLOB_END, job_id=job_id, rel_path=rel, missing=True)
                )
            return
        # 归属校验：只接收当前持有任务的输入文件，job_id 必须是合法 id 形态
        # （防「../../」之类路径段借 job_id 穿越工作目录）
        if (
            not self.current_job
            or job_id != self.current_job
            or not re.fullmatch(r"[A-Za-z0-9_-]+", job_id)
        ):
            self._emit_log(job_id or "?", "error", "blob.begin 任务归属无效，已拒收")
            self._finish_input_wait(rel)
            return
        try:
            rel = sanitize_rel_path(rel)
            target = safe_join(self.config.work_root / job_id / "src", rel)
        except UploadError as exc:
            self._emit_log(job_id, "error", f"非法文件路径：{exc}")
            self._finish_input_wait(str(frame.get("rel_path") or ""))
            return
        self._on_blob_end()  # 防御：上一次没收干净
        target.parent.mkdir(parents=True, exist_ok=True)
        self._receiving = {"job_id": job_id, "rel_path": rel, "handle": open(target, "wb")}

    def _on_binary(self, chunk: bytes) -> None:
        if not self._receiving:
            return
        self._receiving["handle"].write(chunk)

    def _on_blob_end(self) -> None:
        state, self._receiving = self._receiving, None
        if not state:
            return
        with contextlib.suppress(Exception):
            state["handle"].close()
        self._finish_input_wait(str(state.get("rel_path") or ""))

    async def _fetch_inputs(self, socket, job_id: str, files: list) -> None:
        """逐个 blob.get，并等收完再继续（与 Hub 归属校验、流水线顺序一致）。"""
        for item in files or []:
            rel = str(item.get("rel_path") or "")
            if not rel:
                continue
            fut: asyncio.Future = asyncio.get_running_loop().create_future()
            self._input_waits[rel] = fut
            try:
                await self._send_json(
                    make_frame(MSG.BLOB_GET, job_id=job_id, rel_path=rel, kind="input")
                )
                await asyncio.wait_for(fut, timeout=120)
            finally:
                self._input_waits.pop(rel, None)

    # -- 任务 --------------------------------------------------------
    async def _reject_job(self, job_id: str, reason: str) -> None:
        """拒单必须回 job.result(ok=False)，让 Hub 立即收敛状态释放占位。"""
        logger.error("拒绝任务 %s：%s", job_id, reason)
        with contextlib.suppress(Exception):
            await self._send_json(
                make_frame(MSG.JOB_RESULT, job_id=job_id, ok=False, error=reason, step="pending"),
                timeout=30,
            )

    async def _on_job_assign(self, socket, frame: dict) -> None:
        job_id = str(frame.get("job_id") or "")
        sig = str(frame.get("sig") or "")
        expires = int(frame.get("expires_at") or 0)
        payload_sig = str(frame.get("payload_sig") or "")
        model_classes = tuple(frame.get("model_classes") or ())

        if not verify_job(self.config.worker_key, job_id, sig, expires):
            await self._reject_job(job_id, "任务签名无效")
            return
        # 内容签名：覆盖全部业务字段，防 MITM 保留合法 sig 篡改任务内容。
        # 新 Agent 强制要求（旧 Hub 不带 payload_sig 时拒单，提示升级）。
        payload = {
            key: frame.get(key)
            for key in ("job_id", "wc_version", "model_classes", "files", "label", "options")
        }
        if not verify_job_payload(
            self.config.worker_key, job_id, payload, payload_sig, expires
        ):
            await self._reject_job(job_id, "任务内容签名缺失或无效（请升级 Hub 与 Agent 到配套版本）")
            return
        if job_id in self._executed:
            await self._reject_job(job_id, "重复派发：该任务已执行过（防重放）")
            return
        if self.current_job or (self._job_task and not self._job_task.done() and self._job_task is not asyncio.current_task()):
            await self._reject_job(job_id, "节点忙碌：上一任务尚未结束")
            return
        if self._cleanup_busy:
            await self._reject_job(job_id, "节点忙碌：包清理进行中")
            return

        self._remember_executed(job_id)
        self.current_job = job_id
        self.cancel_token = CancelToken()
        src_dir = self.config.work_root / job_id / "src"
        gen_dir = self.config.work_root / job_id / "gen"
        src_dir.mkdir(parents=True, exist_ok=True)
        gen_dir.mkdir(parents=True, exist_ok=True)
        self._emit(MSG.JOB_ACCEPTED, {"job_id": job_id, "step": "prepare"})

        try:
            await self._fetch_inputs(socket, job_id, list(frame.get("files") or []))

            options = frame.get("options") or {}
            encoding = self._resolve_encoding(src_dir, options)
            prefixes = self._resolve_prefixes(options)
            runner = ModelingRunner(
                on_log=lambda level, message, step: self._emit_log(
                    job_id, level, message, step
                ),
                on_step=lambda step: self._emit(
                    MSG.JOB_ACCEPTED, {"job_id": job_id, "step": step.value}
                ),
                cancel=self.cancel_token,
            )
            result: RunResult = await asyncio.to_thread(
                runner.run,
                RunRequest(
                    job_id=job_id,
                    model_classes=model_classes,
                    upload_dir=str(src_dir),
                    result_dir=str(gen_dir),
                    session=self._build_session(
                        src_dir,
                        gen_dir,
                        model_classes,
                        encoding=encoding,
                        cleanup_prefixes=prefixes,
                    ),
                    label=str(frame.get("label") or ""),
                ),
            )

            await self._upload_results(socket, job_id, gen_dir)

            # 经活动连接发送：断线时等重连补发（Hub 新会话已接管任务归属）
            await self._send_json(
                make_frame(
                    MSG.JOB_RESULT,
                    job_id=job_id,
                    ok=result.ok,
                    error=result.error,
                    step=result.step.value,
                    cleanup_warning=result.cleanup_error,
                )
            )
        except Exception as exc:
            logger.exception("任务执行异常")
            with contextlib.suppress(Exception):
                await self._send_json(
                    make_frame(MSG.JOB_RESULT, job_id=job_id, ok=False, error=str(exc))
                )
        finally:
            # 只收敛本任务的归属（拒单路径不得清掉在跑任务的 current_job）
            if self.current_job == job_id:
                self.current_job = None
                self.cancel_token = None
            self._cleanup(keep=int(self.config.keep_history_days or 0))

    async def _upload_results(self, socket, job_id: str, gen_dir: Path) -> None:
        total = 0
        for path in sorted(gen_dir.rglob("*")):
            if not path.is_file():
                continue
            size = path.stat().st_size
            if total + size > int(self.config.max_result_bytes):
                self._emit_log(
                    job_id,
                    "warning",
                    f"结果体积超过上限 {int(self.config.max_result_bytes) // (1024 * 1024)} MB，已截断",
                    "collect",
                )
                break
            total += size
            rel = path.relative_to(gen_dir).as_posix()
            await self._send_json(
                make_frame(
                    MSG.BLOB_BEGIN, job_id=job_id, kind="result", rel_path=rel, size=size
                )
            )
            with open(path, "rb") as handle:
                while True:
                    chunk = handle.read(64 * 1024)
                    if not chunk:
                        break
                    await self._send_bytes(chunk)
            await self._send_json(
                make_frame(MSG.BLOB_END, job_id=job_id, rel_path=rel, size=size)
            )

    # -- 辅助 --------------------------------------------------------
    def _resolve_encoding(self, src_dir: Path, options: dict) -> str:
        """优先用 Hub 下发的 encoding；缺失或非法时对本地源复检。"""
        offered = str(options.get("encoding") or "").strip()
        if offered:
            try:
                return normalize_encoding(offered)
            except EncodingError:
                pass
        try:
            return detect_java_dir(src_dir)
        except EncodingError:
            return "utf-8"

    def _resolve_prefixes(self, options: dict) -> list[str]:
        raw = options.get("cleanup_prefixes") or []
        if not isinstance(raw, list):
            return []
        try:
            return normalize_package_prefixes(str(item) for item in raw)
        except PackagePrefixError:
            return []

    async def _on_cleanup_assign(self, socket, frame: dict) -> None:
        request_id = str(frame.get("request_id") or "")
        sig = str(frame.get("sig") or "")
        expires = int(frame.get("expires_at") or 0)
        if not verify_cleanup(self.config.worker_key, request_id, sig, expires):
            await self._send_json(
                make_frame(
                    MSG.CLEANUP_RESULT,
                    request_id=request_id,
                    ok=False,
                    error="清理签名无效",
                ),
                timeout=30,
            )
            return
        if self.current_job or self._cleanup_busy:
            await self._send_json(
                make_frame(
                    MSG.CLEANUP_RESULT,
                    request_id=request_id,
                    ok=False,
                    skipped=True,
                    error="节点忙碌，已跳过",
                ),
                timeout=30,
            )
            return
        try:
            prefixes = normalize_package_prefixes(
                str(item) for item in (frame.get("prefixes") or [])
            )
        except PackagePrefixError as exc:
            await self._send_json(
                make_frame(
                    MSG.CLEANUP_RESULT,
                    request_id=request_id,
                    ok=False,
                    error=str(exc),
                ),
                timeout=30,
            )
            return

        session = self._build_session(
            self.config.work_root / "_cleanup" / "src",
            self.config.work_root / "_cleanup" / "gen",
            (),
            cleanup_prefixes=prefixes,
        )

        def _run() -> dict:
            return cleanup_packages(session)

        # 清理与建模互斥（Windchill 不支持并发）：清理期间拒单
        self._cleanup_busy = True
        try:
            outcome = await asyncio.to_thread(_run)
            ok = bool(outcome.get("ok"))
            error = None if ok else str(outcome.get("error") or "清理失败")
        except Exception as exc:
            ok, error = False, str(exc)
        finally:
            self._cleanup_busy = False
        await self._send_json(
            make_frame(
                MSG.CLEANUP_RESULT,
                request_id=request_id,
                ok=ok,
                error=error,
            ),
            timeout=30,
        )

    def _build_session(
        self,
        src_dir: Path,
        gen_dir: Path,
        model_classes: tuple[str, ...] | list[str] = (),
        *,
        encoding: str = "utf-8",
        cleanup_prefixes: list[str] | None = None,
    ) -> ModelingSession:
        ssh = self.config.ssh or {}
        return ModelingSession(
            hostname=str(ssh.get("host") or ""),
            username=str(ssh.get("user") or ""),
            password=str(ssh.get("password") or ""),
            wt_home=self.config.wt_home,
            port=int(ssh.get("port") or 22),
            timeout=int(ssh.get("timeout") or 60),
            local_root=str(src_dir),
            local_base=str(gen_dir),
            model_classes=list(model_classes),
            platform=(str(ssh.get("os") or "").strip() or None),
            encoding=encoding or "utf-8",
            cleanup_prefixes=list(cleanup_prefixes or []),
        )

    def _emit(self, kind: str, payload: dict) -> None:
        """线程安全投递（工作线程 → 事件循环）。

        用 call_soon_threadsafe 入 asyncio.Queue：pump 是纯协程，
        取消即回收，不会像 to_thread(阻塞 get) 那样泄漏线程。
        """
        loop = self._loop
        outbox = self._outbox
        if loop is None or outbox is None:
            return
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(outbox.put_nowait, (kind, payload))

    def _emit_log(self, job_id: str, level: str, message: str, step: Any = None) -> None:
        self._emit(
            MSG.LOG,
            {
                "job_id": job_id,
                "level": str(level),
                "message": str(message),
                "step": None if step is None else str(step),
            },
        )

    def _cleanup(self, *, keep: int) -> None:
        """清理超过保留期的本地任务目录。"""
        root = self.config.work_root
        if not root.exists():
            return
        current = self.current_job
        for entry in root.iterdir():
            if not entry.is_dir() or entry.name == current:
                continue
            try:
                age_days = (time.time() - entry.stat().st_mtime) / 86400
            except OSError:
                continue
            if age_days > max(0, keep):
                shutil.rmtree(entry, ignore_errors=True)