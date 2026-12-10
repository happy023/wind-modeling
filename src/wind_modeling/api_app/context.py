"""应用上下文：把各层组件装配在一起（唯一一处「知道所有组件」的地方）。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from typing import Optional

from ..db import Database, create_database
from ..execution import LogBus, LocalExecutionBackend, SshExecutionBackend
from ..scheduler import Scheduler
from ..services import JobService, WorkerRegistry
from ..services.auth_service import AuthService
from ..services.cleanup_service import CleanupService
from ..services.pairing_service import PairingService
from ..services.health import WorkerHealthProbe
from ..services.rate_limit import RateLimiter
from ..services.retention import RetentionService
from ..settings import Settings, get_settings
from ..worker_agent.gateway import AgentGateway

__all__ = ["AppContext", "build_context"]


@dataclass
class AppContext:
    settings: Settings
    db: Database
    registry: WorkerRegistry
    jobs: JobService
    logbus: LogBus
    scheduler: Scheduler
    pairing: PairingService
    auth: AuthService
    retention: RetentionService
    health: WorkerHealthProbe
    cleanup: CleanupService
    backends: dict = field(default_factory=dict)
    gateway: Optional[AgentGateway] = None
    # 应用级限流器（每个 app 实例独立，测试间天然隔离）
    login_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(10, 300))
    register_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(5, 3600))
    _janitor: Optional[asyncio.Task] = None
    _prober: Optional[asyncio.Task] = None

    # ---- 生命周期 ---------------------------------------------------
    def startup(self) -> "AppContext":
        self.settings.ensure_dirs()
        sync = self.registry.sync_managed_servers(
            servers_file=str(self.settings.servers_file) if self.settings.servers_file else None
        )
        recovered = self.registry.recover_on_startup()
        self.cleanup.ensure_defaults()
        return self

    async def start_background(self) -> None:
        await self.logbus.start()
        await self.scheduler.start()
        self._janitor = asyncio.create_task(self._janitor_loop(), name="wm-janitor")
        self._prober = asyncio.create_task(self._prober_loop(), name="wm-health")

    async def shutdown(self) -> None:
        for name in ("_janitor", "_prober"):
            task = getattr(self, name)
            setattr(self, name, None)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await self.scheduler.stop()
        await self.logbus.stop()
        self.db.dispose()

    async def _prober_loop(self) -> None:
        """周期探测 ssh 建模机在线状态（Agent 由心跳自行上报）。"""
        while True:
            try:
                await self.health.run_once()
            except Exception as exc:  # 探测失败不该影响服务
                logging.getLogger("wind_modeling").warning("建模机探测失败: %s", exc)
            await asyncio.sleep(self.health.interval)

    async def _janitor_loop(self, interval: float = 3600.0) -> None:
        """每小时清理一次过期产物。"""
        while True:
            await asyncio.sleep(interval)
            try:
                await asyncio.to_thread(self.retention.run_once)
            except Exception as exc:  # 清理失败不该影响服务
                logging.getLogger("wind_modeling").warning("产物清理失败: %s", exc)


def build_context(
    settings: Optional[Settings] = None,
    *,
    db: Optional[Database] = None,
    scheduler: Optional[Scheduler] = None,
) -> AppContext:
    """装配生产环境上下文。

    依赖注入的关键点：调度器既是执行回调的实现方，又需要引用后端，
    因此这里用「先建调度器、再把后端塞进去」的两步走，避免互相持有。
    """
    settings = settings or get_settings()
    database = db or create_database(settings.resolved_database_url, echo=False)
    registry = WorkerRegistry(
        database, servers_file=str(settings.servers_file) if settings.servers_file else None
    )
    logbus = LogBus(database)
    jobs = JobService(database)

    the_scheduler = scheduler or Scheduler(
        db=database,
        registry=registry,
        logbus=logbus,
        settings=settings,
        backends={},
    )

    ssh_backend = SshExecutionBackend(
        callbacks=the_scheduler,
        build_session=lambda worker_id, task: registry.build_session(worker_id, task),
    )
    local_backend = LocalExecutionBackend(
        callbacks=the_scheduler,
        resolve_server=lambda worker_id: registry.resolve_server(worker_id),
    )
    gateway = AgentGateway(
        db=database,
        registry=registry,
        settings=settings,
        callbacks=the_scheduler,
        heartbeat_seconds=settings.heartbeat_interval_seconds,
    )
    backends: dict = {"ssh": ssh_backend, "agent": gateway, "local": local_backend}
    the_scheduler._backends.update(backends)  # noqa: SLF001 - 装配期注入，非运行期操作

    return AppContext(
        settings=settings,
        db=database,
        registry=registry,
        jobs=jobs,
        logbus=logbus,
        scheduler=the_scheduler,
        pairing=PairingService(database),
        auth=AuthService(database, settings),
        retention=RetentionService(database, settings),
        health=WorkerHealthProbe(database, registry),
        cleanup=CleanupService(database, registry=registry, gateway=gateway),
        backends=backends,
        gateway=gateway,
    )