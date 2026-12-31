"""调度器：排队、派发、巡检、失败转移。

**唯一状态机**：任务执行状态只有这里能改（后端通过 ``ExecutionCallbacks``
把结果报回来）。整个 tick 在事件循环里串行执行，配合仓储层的条件更新，
即使将来多进程部署也不会重复派发。

一次 tick 做三件事::

    1) 巡检 reconcile  —— 心跳超时 / 启动超时 / 超过最长执行时间 → lost 或 failed
    2) 派发 dispatch  —— 队列按 (优先级, 入队时间) 取队首，匹配空闲节点
    3) 取消 cancel    —— 用户已请求取消的任务通知执行端

离线节点按配置分配独立工作目录。SSH 和 Agent 每台同时执行一个任务。
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Sequence

from ..core.job import JobStatus, JobStep
from ..core.logs import LogLevel
from ..core.worker import Worker, WorkerKind
from ..db import Database
from ..db.repositories import JobRepository, WorkerRepository
from ..execution.backend import ExecutionCallbacks, ExecutionTask
from ..execution.logbus import LogBus
from ..services.admission import can_dispatch, serialize, role_of, disk_state
from ..services.mapping import worker_to_domain
from ..services.worker_registry import WorkerRegistry
from ..settings import Settings

__all__ = ["Scheduler"]

#: dispatching 超过该秒数仍未进入 running → 认为执行端没接住，重新排队
DISPATCH_GRACE_SECONDS = 60.0

#: 重排队次数超过该值时，往任务日志里写一条告警。
#: 默认不限重试（``job_max_attempts=0``），若环境持续异常，任务可能长期反复重排队，
#: 这条告警用来让这种情况在日志与「监控」页可见，而不是静默打转。
RETRY_WARN_THRESHOLD = 10


def retryable(attempt: int, limit: int) -> bool:
    """是否还允许重排队。``limit <= 0`` 表示**不限次数**。"""
    return limit <= 0 or int(attempt) < int(limit)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass
class TickReport:
    """一次 tick 的结果，便于测试与监控。"""

    dispatched: list[str]
    requeued: list[str]
    failed: list[str]
    offline_workers: list[str]
    canceled: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(
            self.dispatched or self.requeued or self.failed or self.offline_workers or self.canceled
        )


class Scheduler:
    def __init__(
        self,
        *,
        db: Database,
        registry: WorkerRegistry,
        logbus: LogBus,
        settings: Settings,
        backends: dict[str, ExecutionCallbacks | object],
    ) -> None:
        self._db = db
        self._registry = registry
        self._logbus = logbus
        self._settings = settings
        self._backends = backends  # kind → backend（backend 实现 ExecutionBackend 协议）
        self.jobs = JobRepository()
        self.workers = WorkerRepository()
        self._task: Optional[asyncio.Task] = None
        self._stopping = asyncio.Event()
        self.ticks = 0
        self.dispatched_total = 0
        self.last_tick_at: Optional[datetime] = None

    # ---- 生命周期 ---------------------------------------------------
    async def start(self) -> None:
        if self._task is not None:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="wm-scheduler")

    async def stop(self) -> None:
        self._stopping.set()
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _loop(self) -> None:
        interval = max(0.1, float(self._settings.scheduler_tick_seconds))
        while not self._stopping.is_set():
            try:
                self.tick()
            except Exception as exc:  # 调度器绝不能因为一次异常而停摆
                self._logbus.submit(
                    "scheduler", f"调度 tick 异常: {exc}", LogLevel.ERROR, "scheduler"
                )
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=interval)

    # ---- 主循环 -----------------------------------------------------
    def tick(self) -> TickReport:
        self.ticks += 1
        self.last_tick_at = datetime.now(timezone.utc)
        offline = self._reap_offline_workers()
        requeued, failed = self._reconcile_stalled_jobs()
        failed += self._enforce_timeouts()
        self._release_stale_workers()
        dispatched = self._dispatch()
        canceled = self.handle_cancel_requested()
        return TickReport(
            dispatched=dispatched,
            requeued=requeued,
            failed=failed,
            offline_workers=offline,
            canceled=canceled,
        )

    # ---- 1) 巡检 ----------------------------------------------------
    def _reap_offline_workers(self) -> list[str]:
        timeout = float(self._settings.heartbeat_timeout_seconds)
        try:
            return self._registry.reap_stale_agents(timeout_seconds=timeout)
        except Exception:
            return []

    def _reconcile_stalled_jobs(self) -> tuple[list[str], list[str]]:
        """处理「执行端失联 / 接单后迟迟不动」的任务。

        失联处理严格按状态机走：``running → lost → queued``（可重试）
        或 ``running → lost → failed``（设置了重试上限且已耗尽）。
        默认不限重试次数（``job_max_attempts=0``）。
        """
        requeued: list[str] = []
        failed: list[str] = []
        max_attempts = int(self._settings.job_max_attempts)
        warned: list[str] = []
        with self._db.write_session() as session:
            rows = self.jobs.list(
                session,
                statuses=[
                    JobStatus.DISPATCHING,
                    JobStatus.RUNNING,
                    JobStatus.CANCELING,
                    JobStatus.LOST,
                ],
            )
            now = datetime.now(timezone.utc)
            for row in rows:
                reason = ""
                if row.status == JobStatus.DISPATCHING.value:
                    touched = _aware(row.updated_at)
                    if touched and (now - touched).total_seconds() > DISPATCH_GRACE_SECONDS:
                        # 重排前必须确认执行端已停：仍在跑（慢连接/拒单循环）先取消，
                        # 等它真正退出再重排，避免同机双执行
                        if self._execution_alive(row.worker_id, row.id):
                            self._cancel_execution(row.worker_id, row.id)
                            continue
                        reason = "执行端未在超时时间内接单"
                elif row.status == JobStatus.RUNNING.value:
                    if not self._backend_alive(row.worker_id, row.id):
                        reason = "执行端失联（心跳超时或连接中断）"
                elif row.status == JobStatus.CANCELING.value:
                    if not self._backend_alive(row.worker_id, row.id):
                        # 取消中失联：按取消意图收敛，不重排（避免违背用户取消）
                        moved = self.jobs.transition(
                            session,
                            row.id,
                            from_statuses=[JobStatus.CANCELING],
                            to_status=JobStatus.CANCELED,
                            note="取消中执行端失联，按取消收敛",
                            clear_error=True,
                        )
                        if moved and row.worker_id:
                            self.workers.detach_job(session, row.worker_id, job_id=row.id)
                        continue
                elif row.status == JobStatus.LOST.value:
                    # 收敛：lost 不会永远挂着——能重试就回队列，不能重试才判失败
                    if retryable(row.attempt, max_attempts):
                        self.jobs.transition(
                            session,
                            row.id,
                            from_statuses=[JobStatus.LOST],
                            to_status=JobStatus.QUEUED,
                            step=JobStep.PENDING.value,
                            clear_error=True,
                            note="执行端失联 → 重新排队",
                        )
                        requeued.append(row.id)
                    else:
                        self.jobs.transition(
                            session,
                            row.id,
                            from_statuses=[JobStatus.LOST],
                            to_status=JobStatus.FAILED,
                            error=f"{row.error or '执行端失联'}（已达最大重试次数 {max_attempts}）",
                            note="失联任务收尾",
                        )
                        failed.append(row.id)
                    continue
                if not reason:
                    continue
                if retryable(row.attempt, max_attempts):
                    # 可重试：先落到 lost（唯一允许的失联终态），再回队列。
                    # 先迁移成功才释放节点（守卫式 detach，防清掉他人占用）
                    moved = self.jobs.transition(
                        session,
                        row.id,
                        from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING],
                        to_status=JobStatus.LOST,
                        error=reason,
                        note=reason,
                    )
                    if moved:
                        if row.worker_id:
                            self.workers.detach_job(session, row.worker_id, job_id=row.id)
                        self.jobs.transition(
                            session,
                            row.id,
                            from_statuses=[JobStatus.LOST],
                            to_status=JobStatus.QUEUED,
                            step=JobStep.PENDING.value,
                            clear_error=True,
                            note=f"{reason} → 重新排队",
                        )
                        requeued.append(row.id)
                        if int(row.attempt) >= RETRY_WARN_THRESHOLD:
                            warned.append(row.id)
                else:
                    moved = self.jobs.transition(
                        session,
                        row.id,
                        from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING],
                        to_status=JobStatus.FAILED,
                        error=f"{reason}（已达最大重试次数 {max_attempts}）",
                        note=reason,
                    )
                    if moved:
                        if row.worker_id:
                            self.workers.detach_job(session, row.worker_id, job_id=row.id)
                        failed.append(row.id)
        for job_id in warned:
            self._logbus.submit(
                job_id,
                f"该任务已重排队 {RETRY_WARN_THRESHOLD} 次以上仍未成功，请检查建模机状态或网络",
                LogLevel.WARNING,
                "pending",
            )
        for job_id in requeued:
            self._logbus.submit(
                job_id, "执行端异常，任务已重新排队", LogLevel.WARNING, "pending"
            )
        for job_id in failed:
            self._logbus.submit(
                job_id, "执行端失联且已达最大重试次数，任务失败", LogLevel.ERROR, "pending"
            )
        return requeued, failed

    def _enforce_timeouts(self) -> list[str]:
        """超过 ``job_timeout_seconds`` 的任务判失败，避免僵尸任务永久占位。"""
        global_limit = float(self._settings.job_timeout_seconds)
        failed: list[tuple[str, str]] = []
        now = datetime.now(timezone.utc)
        with self._db.write_session() as session:
            rows = self.jobs.list(session, statuses=[JobStatus.RUNNING, JobStatus.CANCELING])
            for row in rows:
                role = role_of(session, row.owner_user_id)
                limit = getattr(self._settings.security, role, self._settings.security.guest).timeout
                if global_limit > 0:
                    limit = min(limit, global_limit)
                started = _aware(row.started_at)
                if not started or (now - started).total_seconds() <= limit:
                    continue
                # 先通知执行端停止；节点是否释放取决于执行端是否真的停了
                self._cancel_execution(row.worker_id, row.id)
                if row.status == JobStatus.CANCELING.value:
                    moved = self.jobs.transition(
                        session,
                        row.id,
                        from_statuses=[JobStatus.CANCELING],
                        to_status=JobStatus.CANCELED,
                        note="取消中执行超时，按取消收敛",
                        clear_error=True,
                    )
                else:
                    moved = self.jobs.transition(
                        session,
                        row.id,
                        from_statuses=[JobStatus.RUNNING],
                        to_status=JobStatus.FAILED,
                        error=f"执行超时（超过 {int(limit)} 秒）",
                        note="超时强制结束",
                    )
                if not moved:
                    continue
                # 执行端仍在跑（SSH 线程/远端 ant 未退出）→ 保持占用，
                # 由 _release_stale_workers 在其真正停止后释放，杜绝同机并发
                if row.worker_id and not self._execution_alive(row.worker_id, row.id):
                    self.workers.detach_job(session, row.worker_id, job_id=row.id)
                failed.append((row.id, row.step))
        for job_id, step in failed:
            self._logbus.submit(job_id, "任务执行超时，已强制结束", LogLevel.ERROR, step)
        return [job_id for job_id, _ in failed]

    def _release_stale_workers(self) -> list[str]:
        """释放「占用已失效」的节点（守卫式，第二道自愈）。

        覆盖：任务已终态/已重排队/不存在，但节点仍被占住（历史竞态残留、
        超时后执行端刚退出等）。cleanup 占位与仍在执行的任务不碰。
        """
        released: list[str] = []
        active = {
            JobStatus.DISPATCHING.value,
            JobStatus.RUNNING.value,
            JobStatus.CANCELING.value,
        }
        with self._db.write_session() as session:
            for row in self.workers.list(session):
                job_id = row.current_job_id
                if not job_id or str(job_id).startswith("cleanup:"):
                    continue
                job = self.jobs.get(session, job_id)
                if job is not None and job.status in active:
                    continue
                if self._execution_alive(row.id, job_id):
                    continue
                self.workers.detach_job(session, row.id, job_id=job_id)
                released.append(row.id)
        return released

    def _backend_for(self, worker_id: Optional[str]):
        if not worker_id:
            return None
        snapshot = self._registry.snapshot(worker_id)
        if snapshot is None:
            return None
        return self._backends.get(snapshot.kind.value)

    def _execution_alive(self, worker_id: Optional[str], job_id: str) -> bool:
        """执行端是否仍持有该任务（不看节点 usable，只看执行句柄）。"""
        backend = self._backend_for(worker_id)
        alive = getattr(backend, "is_running", None)
        return bool(alive is not None and alive(job_id))

    def _cancel_execution(self, worker_id: Optional[str], job_id: str) -> None:
        backend = self._backend_for(worker_id)
        if backend is not None:
            self._spawn_cancel(backend, job_id)

    # ---- 2) 派发 ----------------------------------------------------
    def _dispatch(self) -> list[str]:
        """按队列顺序把任务派给空闲且版本匹配的节点。"""
        dispatched: list[str] = []
        if disk_state(self._settings)[1]:
            return dispatched

        with self._db.read_session() as session:
            pending = []
            for row in self.workers.free_candidates(session):
                worker = self._to_domain(row)
                capacity = self.workers.available(session, row)
                offset = 0
                while capacity:
                    batch = self.jobs.next_queued(
                        session, preferred_worker_id=row.id, offset=offset, limit=32
                    )
                    for job in batch:
                        if not can_dispatch(session, self._settings.security, job, row):
                            continue
                        if self._pick_worker([worker], job.requested_version, preferred_worker_id=row.id):
                            pending.append((job, worker))
                            capacity -= 1
                            if not capacity:
                                break
                    if len(batch) < 32:
                        break
                    offset += len(batch)

        for job, target in pending:
            task = self._build_task(job, target)
            if not self._start_job(job.id, target.id):
                continue  # 抢占失败（并发写），下一轮重试
            dispatched.append(job.id)
            self.dispatched_total += 1
            backend = self._backends.get(target.kind.value)
            if backend is None:
                self._fail_job(job.id, f"没有可用的 {target.kind.value} 执行后端")
                continue
            self._logbus.submit(
                job.id,
                f"已派发给建模机「{target.display_label}」"
                f"（版本 {job.requested_version or '自动'}）",
                LogLevel.INFO,
                "pending",
            )
            self._spawn_submit(backend, task)
        return dispatched

    def _pick_worker(
        self,
        workers: Sequence[Worker],
        requested_version: Optional[str],
        *,
        preferred_worker_id: Optional[str] = None,
    ) -> Optional[Worker]:
        """只派给任务指定的建模机；未指定或该机不可用则等待，绝不改派其它机。"""
        preferred = (preferred_worker_id or "").strip()
        if not preferred:
            return None
        for worker in workers:
            if (
                worker.id == preferred
                and worker.usable
                and worker.capabilities.supports(requested_version)
            ):
                return worker
        return None

    def _start_job(self, job_id: str, worker_id: str) -> bool:
        """原子地「占住节点 + 迁移任务状态」。

        迁移失败（如读队列快照后任务被用户取消）必须**同事务回滚占用**，
        否则节点被一个不会执行的任务永久占住（该机队列停摆）。
        """
        with self._db.write_session() as session:
            serialize(session)
            job = self.jobs.get(session, job_id)
            worker = self.workers.get(session, worker_id)
            if (not job or not worker or job.preferred_worker_id != worker_id
                    or not can_dispatch(session, self._settings.security, job, worker)):
                return False
            if not self.workers.attach_job(session, worker_id, job_id):
                return False
            moved = self.jobs.transition(
                session,
                job_id,
                from_statuses=[JobStatus.QUEUED],
                to_status=JobStatus.DISPATCHING,
                worker_id=worker_id,
                step=JobStep.PENDING.value,
                note="已派发",
            )
            if not moved:
                self.workers.detach_job(session, worker_id, job_id=job_id)
                return False
            self.jobs.increment_attempt(session, job_id)
            return True

    def _build_task(self, job, worker: Worker) -> ExecutionTask:
        job_id = job.id
        settings = self._settings
        encoding = getattr(job, "source_encoding", None) or "utf-8"
        local = {}
        if worker.kind == WorkerKind.LOCAL:
            with self._db.read_session() as session:
                role = role_of(session, job.owner_user_id)
            limit = getattr(settings.security, role, settings.security.guest).timeout
            if settings.job_timeout_seconds > 0:
                limit = min(limit, settings.job_timeout_seconds)
            local = {"timeout": limit}
        return ExecutionTask(
            job_id=job_id,
            worker_id=worker.id,
            worker_kind=worker.kind.value,
            wc_version=job.requested_version,
            model_classes=tuple(job.model_classes or ()),
            upload_dir=str(settings.job_upload_dir(job_id)),
            result_dir=str(settings.job_result_dir(job_id)),
            label=job.label or "",
            submitted_by=job.submitted_by or "",
            extra={
                **local,
                "encoding": encoding,
                "cleanup_prefixes": self._cleanup_prefixes(),
            },
        )

    def _cleanup_prefixes(self) -> list[str]:
        from ..db.repositories.site_settings import (
            KEY_CLEANUP_PACKAGE_PREFIXES,
            SiteSettingsRepository,
        )
        from ..core.package_prefixes import (
            DEFAULT_CLEANUP_PREFIXES,
            PackagePrefixError,
            prefixes_from_json,
        )

        with self._db.read_session() as session:
            raw = SiteSettingsRepository().get_many(
                session, [KEY_CLEANUP_PACKAGE_PREFIXES]
            )
        if KEY_CLEANUP_PACKAGE_PREFIXES not in raw:
            return list(DEFAULT_CLEANUP_PREFIXES)
        try:
            return prefixes_from_json(raw[KEY_CLEANUP_PACKAGE_PREFIXES])
        except PackagePrefixError:
            return list(DEFAULT_CLEANUP_PREFIXES)

    def _spawn_submit(self, backend, task: ExecutionTask) -> None:
        """``submit`` 是协程，但不能在本 tick 里等它——否则一台慢节点会拖住整个队列。"""
        self._spawn(backend.submit(task), name=f"wm-submit-{task.job_id[-8:]}")

    @staticmethod
    def _spawn(coro, *, name: str) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # 没有事件循环（脚本 / 单元测试）：就地同步执行完
            asyncio.run(coro)
            return
        with contextlib.suppress(RuntimeError):
            loop.create_task(coro, name=name)

    # ---- 3) 取消 ----------------------------------------------------
    def handle_cancel_requested(self) -> list[str]:
        """把用户的取消意图转达给执行端（含「已派发但还没开始」的窗口）。"""
        notified: list[str] = []
        with self._db.read_session() as session:
            rows = self.jobs.list(
                session,
                statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING, JobStatus.CANCELING],
            )
        for row in rows:
            if not row.cancel_requested:
                continue
            backend = None
            if row.worker_id:
                snapshot = self._registry.snapshot(row.worker_id)
                if snapshot is not None:
                    backend = self._backends.get(snapshot.kind.value)
            if backend is not None:
                self._spawn_cancel(backend, row.id)
            notified.append(row.id)
        return notified

    def _spawn_cancel(self, backend, job_id: str) -> None:
        self._spawn(backend.cancel(job_id), name=f"wm-cancel-{job_id[-8:]}")

    # ---- ExecutionCallbacks（后端回调） -------------------------------
    def on_step(self, job_id: str, step: JobStep) -> None:
        with self._db.write_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None or row.status in (
                JobStatus.SUCCEEDED.value,
                JobStatus.FAILED.value,
                JobStatus.CANCELED.value,
            ):
                return
            if row.status == JobStatus.DISPATCHING.value:
                self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.DISPATCHING],
                    to_status=JobStatus.RUNNING,
                    note="开始执行",
                )
            row.step = step.value

    def on_log(
        self, job_id: str, level: str, message: str, step: Optional[str] = None
    ) -> None:
        self._logbus.submit(job_id, message, level, step)

    def on_finished(
        self,
        job_id: str,
        *,
        ok: bool,
        error: Optional[str],
        step: str = "",
        cleanup_warning: Optional[str] = None,
    ) -> None:
        warning = (cleanup_warning or "").strip() or None
        with self._db.write_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                return
            worker_id = row.worker_id
            canceled = bool(row.cancel_requested)
            clean_kwargs = {
                "cleanup_warning": warning,
                "clear_cleanup_warning": warning is None,
            }
            # 先条件迁移，成功后才守卫式释放节点：
            # 迁移失败说明任务已被他方收敛（超时/失联/重排），此时节点可能
            # 已在执行其它任务，绝不能无条件 detach（同机并发红线）。
            if canceled:
                moved = self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING, JobStatus.CANCELING],
                    to_status=JobStatus.CANCELED,
                    note="用户取消",
                    clear_error=True,
                    **clean_kwargs,
                )
            elif ok:
                if row.status == JobStatus.DISPATCHING.value:
                    # 结果先于接单到达：按领域表补一步 DISPATCHING→RUNNING
                    self.jobs.transition(
                        session,
                        job_id,
                        from_statuses=[JobStatus.DISPATCHING],
                        to_status=JobStatus.RUNNING,
                        note="结果先于接单到达",
                    )
                moved = self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.RUNNING],
                    to_status=JobStatus.SUCCEEDED,
                    step=step or JobStep.DONE.value,
                    clear_error=True,
                    note="执行完成",
                    **clean_kwargs,
                )
            else:
                moved = self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING, JobStatus.CANCELING],
                    to_status=JobStatus.FAILED,
                    step=step or row.step,
                    error=error or "未知错误",
                    note="执行失败",
                    **clean_kwargs,
                )
            if moved and worker_id:
                self.workers.detach_job(session, worker_id, job_id=job_id)
        if warning:
            self._logbus.submit(job_id, f"清理警告: {warning}", "warning", step or None)

    def on_lost(self, job_id: str, *, reason: str) -> None:
        with self._db.write_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                return
            if row.status == JobStatus.CANCELING.value:
                # 取消中失联：按取消意图收敛，不重排
                moved = self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.CANCELING],
                    to_status=JobStatus.CANCELED,
                    note=f"{reason}（取消中，按取消收敛）",
                    clear_error=True,
                )
            else:
                moved = self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING],
                    to_status=JobStatus.LOST,
                    error=reason,
                    note=reason,
                )
            if moved and row.worker_id:
                self.workers.detach_job(session, row.worker_id, job_id=job_id)

    # ---- 辅助 -------------------------------------------------------
    def _fail_job(self, job_id: str, error: str) -> None:
        with self._db.write_session() as session:
            row = self.jobs.get(session, job_id)
            if row is None:
                return
            moved = self.jobs.transition(
                session,
                job_id,
                from_statuses=[JobStatus.DISPATCHING],
                to_status=JobStatus.FAILED,
                error=error,
                note=error,
            )
            if moved and row.worker_id:
                self.workers.detach_job(session, row.worker_id, job_id=job_id)
        self._logbus.submit(job_id, error, LogLevel.ERROR, "pending")

    def _backend_alive(self, worker_id: Optional[str], job_id: str) -> bool:
        """执行端是否还持有该任务（SSH 在本地线程句柄；Agent 由网关判断）。"""
        if not worker_id:
            return False
        snapshot = self._registry.snapshot(worker_id)
        if snapshot is None or not snapshot.usable:
            return False
        backend = self._backends.get(snapshot.kind.value)
        if backend is None:
            return False
        alive = getattr(backend, "is_running", None)
        if alive is None:
            return True
        return bool(alive(job_id))

    @staticmethod
    def _to_domain(row) -> Worker:
        return worker_to_domain(row)

    def stats(self) -> dict:
        with self._db.read_session() as session:
            return {
                "ticks": self.ticks,
                "dispatched_total": self.dispatched_total,
                "last_tick_at": self.last_tick_at.isoformat() if self.last_tick_at else None,
                "jobs": self.jobs.counts_by_status(session),
                "workers": self.workers.counts(session),
            }