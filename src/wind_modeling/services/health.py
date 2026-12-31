"""建模机在线探测。

问题：Agent 节点有心跳，能判断在线/离线；但 **ssh / local 节点没有心跳**——
数据库里永远显示 online，于是版本下拉框里会出现「其实连不上的机器」，
用户选了之后任务只能默默排队。

方案：
- ssh：对 TCP 端口连通性探测（只握手不认证，2 秒超时）；
- local：检查本机 ``toolkit_root`` 工具包路径是否齐全。

约束：
- 探测只改 ``status``，不碰 ``current_job_id``；**忙碌中的节点不探测**，
  避免把正在跑任务的节点刷成 offline；
- 探测失败不抛异常（单台机不可达不该影响整体）；
- 频率由调用方控制（默认 30 秒一次），结果对调度器直接可见——
  offline 的节点不会被 ``free_candidates`` 选中，因此不会发生「明知连不上还派单」。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Optional

from ..core.worker import WorkerKind, WorkerStatus
from ..db import Database
from ..db.repositories import WorkerRepository
from ..execution.local_backend import toolkit_is_ready

__all__ = ["ProbeResult", "WorkerHealthProbe", "PROBE_INTERVAL_SECONDS"]

logger = logging.getLogger("wind_modeling.health")

#: 建议探测间隔（秒）
PROBE_INTERVAL_SECONDS = 30.0
#: 单台机器的连接超时（秒）
PROBE_TIMEOUT_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class ProbeResult:
    worker_id: str
    label: str
    online: bool
    latency_ms: Optional[int] = None
    error: str = ""
    jdk_version: str = ""

    def to_dict(self) -> dict:
        return {
            "worker_id": self.worker_id,
            "label": self.label,
            "online": self.online,
            "latency_ms": self.latency_ms,
            "error": self.error,
            "jdk_version": self.jdk_version,
        }


class WorkerHealthProbe:
    def __init__(
        self,
        db: Database,
        registry,
        *,
        timeout: float = PROBE_TIMEOUT_SECONDS,
        interval: float = PROBE_INTERVAL_SECONDS,
    ) -> None:
        self._db = db
        self._registry = registry
        self._workers = WorkerRepository()
        self.timeout = float(timeout)
        self.interval = float(interval)
        self.last_run_at: Optional[float] = None
        self.last_results: dict[str, ProbeResult] = {}

    async def run_once(self) -> dict[str, ProbeResult]:
        """探测全部已启用的 ssh / local 节点，返回 ``worker_id → 结果``。"""
        ssh_targets: list[tuple[str, str, str, int]] = []
        local_targets: list[tuple[str, str, str, str, str]] = []  # id, label, toolkit_root, java_home, jdk_version
        busy: set[str] = set()
        with self._db.read_session() as session:
            for row in self._workers.list(session):
                if row.kind not in (WorkerKind.SSH.value, WorkerKind.LOCAL.value):
                    continue
                if not row.enabled:
                    continue
                if row.status == WorkerStatus.CLEANING.value:
                    continue  # 清理占用中的节点不探测、不改状态
                if row.current_job_id:
                    busy.add(row.id)
                    continue
                server = self._registry.resolve_server(row.id)
                if server is None:
                    continue
                label = row.label or row.id
                if row.kind == WorkerKind.LOCAL.value:
                    toolkit = str(getattr(server, "toolkit_root", "") or "")
                    local_targets.append((
                        row.id,
                        label,
                        toolkit,
                        getattr(server, "java_home", ""),
                        str(getattr(server, "jdk_version", "") or ""),
                    ))
                else:
                    ssh_targets.append(
                        (row.id, label, server.host, int(server.port or 22))
                    )

        if not ssh_targets and not local_targets:
            self.last_run_at = time.time()
            return {}

        ssh_outcomes = await asyncio.gather(
            *(self._probe_ssh(*item) for item in ssh_targets), return_exceptions=True
        )
        local_outcomes = await asyncio.gather(
            *(self._probe_local(*item) for item in local_targets), return_exceptions=True
        )

        collected: dict[str, ProbeResult] = {}
        for item, outcome in zip(ssh_targets, ssh_outcomes):
            worker_id, label = item[0], item[1]
            if isinstance(outcome, BaseException):
                outcome = ProbeResult(worker_id, label, online=False, error=str(outcome))
            collected[worker_id] = outcome
        for item, outcome in zip(local_targets, local_outcomes):
            worker_id, label = item[0], item[1]
            if isinstance(outcome, BaseException):
                outcome = ProbeResult(worker_id, label, online=False, error=str(outcome))
            collected[worker_id] = outcome

        with self._db.write_session() as session:
            for result in collected.values():
                if result.worker_id in busy:
                    continue
                row = self._workers.get(session, result.worker_id)
                if row is not None and result.jdk_version and row.jdk_version != result.jdk_version:
                    row.jdk_version = result.jdk_version[:64]
                reason = ""
                if not result.online:
                    reason = (result.error or "不可达")[:200]
                # 条件回写：快照之后节点可能刚被派单（BUSY），
                # 无条件改状态会把忙碌节点刷成 offline → 误判失联重派 → 同机并发
                self._workers.set_status_if_idle(
                    session,
                    result.worker_id,
                    WorkerStatus.ONLINE if result.online else WorkerStatus.OFFLINE,
                    reason=reason,
                )

        self.last_run_at = time.time()
        self.last_results = collected
        offline = [r.label for r in collected.values() if not r.online]
        if offline:
            logger.info("建模机离线: %s", ", ".join(offline))
        return collected

    async def _probe_ssh(self, worker_id: str, label: str, host: str, port: int) -> ProbeResult:
        started = time.perf_counter()
        writer = None
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=self.timeout
            )
            latency = int((time.perf_counter() - started) * 1000)
            return ProbeResult(worker_id, label, online=True, latency_ms=latency)
        except asyncio.TimeoutError:
            return ProbeResult(worker_id, label, online=False, error="连接超时")
        except OSError as exc:
            return ProbeResult(worker_id, label, online=False, error=str(exc))
        finally:
            if writer is not None:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass

    async def _probe_local(
        self,
        worker_id: str,
        label: str,
        toolkit_root: str,
        java_home: str = "",
        jdk_version: str = "",
    ) -> ProbeResult:
        ok, reason = await asyncio.to_thread(toolkit_is_ready, toolkit_root, java_home)
        if ok:
            return ProbeResult(worker_id, label, online=True, latency_ms=0, jdk_version=jdk_version)
        return ProbeResult(
            worker_id, label, online=False, error=reason or "工具包不可用", jdk_version=jdk_version
        )

    def stats(self) -> dict:
        return {
            "interval_seconds": self.interval,
            "timeout_seconds": self.timeout,
            "last_run_at": self.last_run_at,
            "results": {k: v.to_dict() for k, v in self.last_results.items()},
        }