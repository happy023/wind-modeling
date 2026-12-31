"""调度器：排队、并发、版本路由、失联转移、取消、超时。

用假后端（不碰 paramiko）验证四条核心规则：

1. **同节点串行**：一台机器同时只能有一个任务，第二个必须排队；
2. **多节点并行**：两台在线时，两个任务同时跑；
3. **版本路由**：11.0 的任务绝不派给只有 12.0 能力的节点；
4. **失联重试**：执行端掉线后任务回队列仍钉在原指定机（受最大重试次数约束），不改派。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pytest

from wind_modeling.core.job import JobStatus, JobStep
from wind_modeling.core.worker import WorkerCapabilities
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository, WorkerRepository
from wind_modeling.execution.backend import ExecutionTask
from wind_modeling.scheduler import Scheduler
from wind_modeling.services import JobService, WorkerRegistry
from wind_modeling.services.job_service import StoredFile
from wind_modeling.settings import Settings


@dataclass
class FakeBackend:
    """假执行后端：记录收到的任务，可手动驱动「开始 / 完成 / 掉线」。"""

    kind: str = "ssh"
    submitted: list[ExecutionTask] = field(default_factory=list)
    canceled: list[str] = field(default_factory=list)
    auto_finish: bool = False
    fail_with: Optional[str] = None

    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return worker_kind == self.kind

    async def submit(self, task: ExecutionTask) -> None:
        self.submitted.append(task)
        if self.auto_finish:
            self.succeed(task.job_id)

    async def cancel(self, job_id: str) -> None:
        self.canceled.append(job_id)

    def is_running(self, job_id: str) -> bool:
        return any(task.job_id == job_id for task in self.submitted)

    # -- 手动驱动 --
    def succeed(self, job_id: str) -> None:
        self._finish(job_id, ok=True, error=None)

    def fail(self, job_id: str, error: str = "boom") -> None:
        self._finish(job_id, ok=False, error=error)

    def _finish(self, job_id: str, *, ok: bool, error: Optional[str]) -> None:
        self.submitted = [t for t in self.submitted if t.job_id != job_id]


@pytest.fixture()
def env(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        scheduler_tick_seconds=0.05,
        heartbeat_timeout_seconds=30,
        job_timeout_seconds=3600,
        job_max_attempts=2,
    )
    db = create_database(settings.resolved_database_url)
    registry = WorkerRegistry(db, servers_file=str(tmp_path / "servers.yaml"))
    with db.write_session() as session:
        WorkerRepository().sync_managed(session, servers=[])
    env = {
        "db": db,
        "registry": registry,
        "settings": settings,
        "servers": [],  # 累计的 yaml 机器（sync_managed 是全量覆盖语义）
    }
    return env


def _add_worker(env, source_id: str, *, versions=("11.0",), kind: str = "ssh") -> str:
    from tests.test_db import FakeServer

    env["servers"] = [s for s in env["servers"] if s.id != source_id]
    env["servers"].append(FakeServer(source_id, wc_versions=tuple(versions), label=source_id))
    workers = WorkerRepository()
    with env["db"].write_session() as session:
        workers.sync_managed(session, servers=env["servers"])
        return workers.get_by_source_key(session, f"ssh:{source_id}").id


def _add_agent(env, worker_id: str, *, versions=("11.0",)) -> str:
    workers = WorkerRepository()
    with env["db"].write_session() as session:
        workers.register_agent(
            session,
            worker_id=worker_id,
            label=worker_id,
            capabilities=WorkerCapabilities(wc_versions=tuple(versions)),
        )
        return worker_id


def _make_scheduler(env, backend) -> Scheduler:
    from wind_modeling.execution.logbus import LogBus

    logbus = LogBus(env["db"])
    return Scheduler(
        db=env["db"],
        registry=env["registry"],
        logbus=logbus,
        settings=env["settings"],
        backends={"ssh": backend, "agent": backend, "local": backend},
    )


def _any_worker_id(env) -> str:
    with env["db"].read_session() as session:
        rows = WorkerRepository().list(session)
        assert rows, "测试需先 _add_worker"
        return rows[0].id


def _submit(env, version: str = "11.0", **kwargs) -> str:
    service = JobService(env["db"])
    if "preferred_worker_id" not in kwargs:
        kwargs["preferred_worker_id"] = _any_worker_id(env)
    payload = service.create(
        _request(version, **kwargs),
        [StoredFile(rel_path="Foo.java", size=10, sha256="x")],
    )
    return payload["id"]


def _request(version: str, **kwargs):
    from wind_modeling.core.job import JobRequest

    return JobRequest(
        requested_version=version,
        model_classes=("ext.app.Foo",),
        file_names=("Foo.java",),
        **kwargs,
    )


def _status(env, job_id: str) -> str:
    with env["db"].read_session() as session:
        return JobRepository().get(session, job_id).status


def _tick(env, scheduler, backend) -> None:
    scheduler.tick()


# --------------------------------------------------------------------------- #
def test_single_worker_runs_one_job_and_queues_the_rest(env):
    worker_id = _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)

    first = _submit(env)
    second = _submit(env)

    report = scheduler.tick()
    assert report.dispatched == [first]
    assert len(backend.submitted) == 1
    assert backend.submitted[0].worker_id == worker_id
    assert _status(env, first) == JobStatus.DISPATCHING.value
    assert _status(env, second) == JobStatus.QUEUED.value  # 同机排队，不失败

    # 第二轮没有空闲节点 → 仍然排队
    report = scheduler.tick()
    assert report.dispatched == []
    assert _status(env, second) == JobStatus.QUEUED.value


def test_two_workers_run_in_parallel(env):
    a = _add_worker(env, "wc11-a")
    b = _add_worker(env, "wc11-b")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)

    first = _submit(env, preferred_worker_id=a)
    second = _submit(env, preferred_worker_id=b)

    report = scheduler.tick()
    assert sorted(report.dispatched) == sorted([first, second])
    assert len({task.worker_id for task in backend.submitted}) == 2  # 落到不同机器
    assert _status(env, first) == JobStatus.DISPATCHING.value
    assert _status(env, second) == JobStatus.DISPATCHING.value


def test_version_routing_only_matches_capable_worker(env):
    """钉在指定机上时仍校验版本能力：能力不匹配则等待，不改派。"""
    wc12 = _add_worker(env, "wc12", versions=("12.0",))
    wc11 = _add_worker(env, "wc11", versions=("11.0",))
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)

    job11_on_12 = _submit(env, "11.0", preferred_worker_id=wc12)
    job12 = _submit(env, "12.0", preferred_worker_id=wc12)
    job11 = _submit(env, "11.0", preferred_worker_id=wc11)

    report = scheduler.tick()
    assert sorted(report.dispatched) == sorted([job12, job11])
    assert _status(env, job11_on_12) == JobStatus.QUEUED.value
    by_job = {task.job_id: task.worker_id for task in backend.submitted}
    assert by_job[job12] == wc12
    assert by_job[job11] == wc11


def test_preferred_worker_pin_waits_when_busy(env):
    """指定建模机：只派给该机；忙碌时不改派其它同版本机。"""
    a = _add_worker(env, "wc11-a")
    b = _add_worker(env, "wc11-b")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)

    pinned = _submit(env, preferred_worker_id=b)
    other = _submit(env, preferred_worker_id=a)

    report = scheduler.tick()
    assert sorted(report.dispatched) == sorted([pinned, other])
    by_job = {task.job_id: task.worker_id for task in backend.submitted}
    assert by_job[pinned] == b
    assert by_job[other] == a

    # b 仍忙时再提交指定 b 的任务 → 排队，不落到 a
    waiting = _submit(env, preferred_worker_id=b)
    report = scheduler.tick()
    assert report.dispatched == []
    assert _status(env, waiting) == JobStatus.QUEUED.value


def test_job_without_preferred_worker_never_dispatched(env):
    """无指定建模机的历史/异常任务不得被自动派发。"""
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    with env["db"].write_session() as session:
        row = JobRepository().create(
            session,
            requested_version="11.0",
            preferred_worker_id=None,
            model_classes=["ext.app.Foo"],
            file_count=1,
            input_bytes=10,
        )
        job_id = row.id
    report = scheduler.tick()
    assert report.dispatched == []
    assert _status(env, job_id) == JobStatus.QUEUED.value


def test_released_worker_picks_up_next_queued_job(env):
    _add_worker(env, "only-one")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)

    first = _submit(env)
    second = _submit(env)
    scheduler.tick()
    assert _status(env, second) == JobStatus.QUEUED.value

    scheduler.on_step(first, JobStep.PREPARE)  # 第一个任务开始跑
    scheduler.on_finished(first, ok=True, error=None, step=JobStep.DONE.value)
    assert _status(env, first) == JobStatus.SUCCEEDED.value

    report = scheduler.tick()
    assert report.dispatched == [second]


def test_running_timeout_fails_job_and_frees_worker(env):
    worker_id = _add_worker(env, "wc11")
    backend = FakeBackend(auto_finish=False)
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.GENERATE)

    env["settings"].job_timeout_seconds = 1e-9  # 构造「已超时」
    report = scheduler.tick()
    assert report.failed == [job_id]
    assert _status(env, job_id) == JobStatus.FAILED.value
    # 超时必须先通知执行端停止
    assert job_id in backend.canceled
    # 执行端仍在跑 → 节点保持占用（防同机并发，C-3 修复）
    with env["db"].read_session() as session:
        from wind_modeling.db.models import WorkerRow

        assert session.get(WorkerRow, worker_id).current_job_id == job_id
    # 执行端真正停止后，巡检释放节点
    backend.submitted.clear()
    scheduler.tick()
    with env["db"].read_session() as session:
        from wind_modeling.db.models import WorkerRow

        assert session.get(WorkerRow, worker_id).current_job_id is None


def test_start_job_rolls_back_attach_when_job_canceled(env):
    """H-1 回归：读队列快照后任务被取消，占住节点必须同事务回滚。"""
    from wind_modeling.db.models import WorkerRow

    worker_id = _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    JobService(env["db"]).cancel(job_id)  # queued → canceled（竞态窗口）

    assert scheduler._start_job(job_id, worker_id) is False
    with env["db"].read_session() as session:
        assert session.get(WorkerRow, worker_id).current_job_id is None
    # 节点未被假忙占住：后续任务仍可派发
    assert _status(env, job_id) == JobStatus.CANCELED.value


def test_retry_of_canceled_job_can_succeed(env):
    """H-5 回归：执行中被取消的任务，重试后不得被残留取消标志再次自动取消。"""
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.UPLOAD)
    service = JobService(env["db"])
    service.cancel(job_id)  # running → canceling
    scheduler.on_finished(job_id, ok=True, error=None)  # 执行端收尾 → 按取消收敛
    assert _status(env, job_id) == JobStatus.CANCELED.value

    service.retry(job_id)
    assert _status(env, job_id) == JobStatus.QUEUED.value
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.UPLOAD)
    scheduler.on_finished(job_id, ok=True, error=None)
    assert _status(env, job_id) == JobStatus.SUCCEEDED.value


def test_canceling_lost_converges_to_canceled(env):
    """H-4 回归：取消中执行端失联，任务按取消收敛而非永久卡 CANCELING。"""
    from wind_modeling.db.models import WorkerRow

    worker_id = _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.UPLOAD)
    JobService(env["db"]).cancel(job_id)
    assert _status(env, job_id) == JobStatus.CANCELING.value

    backend.submitted.clear()  # 执行端失联
    scheduler.tick()
    assert _status(env, job_id) == JobStatus.CANCELED.value
    with env["db"].read_session() as session:
        assert session.get(WorkerRow, worker_id).current_job_id is None


def test_lost_worker_requeues_job(env):
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.UPLOAD)
    assert _status(env, job_id) == JobStatus.RUNNING.value

    # 执行端失联：backend 手里已经没有这个任务了
    backend.submitted.clear()
    report = scheduler.tick()

    assert report.requeued == [job_id]
    # 同一轮 tick 里立刻重新派发（快速转移），因此状态回到 dispatching
    assert job_id in report.dispatched
    assert _status(env, job_id) == JobStatus.DISPATCHING.value
    events = JobService(env["db"]).detail(job_id)["events"]
    tail = [event["to_status"] for event in events][-3:]
    assert tail == ["lost", "queued", "dispatching"]


def test_lost_worker_gives_up_after_max_attempts(env):
    """显式设置了重试上限时，耗尽后判失败（运营可控）。"""
    env["settings"].job_max_attempts = 2
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)

    for _ in range(4):
        scheduler.tick()
        scheduler.on_step(job_id, JobStep.UPLOAD)
        backend.submitted.clear()

    assert _status(env, job_id) == JobStatus.FAILED.value
    with env["db"].read_session() as session:
        row = JobRepository().get(session, job_id)
        assert "最大重试次数" in (row.error or "")


def test_retries_are_unlimited_by_default(env):
    """默认（job_max_attempts=0）不限次数：反复失联就一直重排队，不会被判失败。"""
    from wind_modeling.settings import Settings

    assert Settings().job_max_attempts == 0, "平台默认应不限重试次数"
    env["settings"].job_max_attempts = 0
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)

    for _ in range(12):
        scheduler.tick()
        scheduler.on_step(job_id, JobStep.UPLOAD)
        backend.submitted.clear()
        # 每一轮都应重新排队（而不是失败）
        assert _status(env, job_id) in (
            JobStatus.QUEUED.value,
            JobStatus.DISPATCHING.value,
            JobStatus.RUNNING.value,
        ), f"第 {_ + 1} 轮意外判失败"

    with env["db"].read_session() as session:
        assert JobRepository().get(session, job_id).attempt >= 10

    # 超过阈值会写一条告警日志，便于在监控/日志里发现异常环境
    from wind_modeling.db.repositories import LogRepository

    scheduler._logbus._drain_sync()  # LogBus 是批量落库，这里强制刷一次
    with env["db"].read_session() as session:
        messages = [row.message for row in LogRepository().tail(session, job_id)]
    assert any("次以上仍未成功" in text for text in messages)


def test_cancel_queued_job_never_dispatches(env):
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)

    JobService(env["db"]).cancel(job_id)
    report = scheduler.tick()
    assert report.dispatched == []
    assert _status(env, job_id) == JobStatus.CANCELED.value


def test_cancel_running_job_is_forwarded_to_backend(env):
    _add_worker(env, "wc11")
    backend = FakeBackend()
    scheduler = _make_scheduler(env, backend)
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.GENERATE)

    JobService(env["db"]).cancel(job_id)
    assert _status(env, job_id) == JobStatus.CANCELING.value
    scheduler.tick()
    assert backend.canceled == [job_id]

    scheduler.on_finished(job_id, ok=False, error="用户取消", step="generate")
    assert _status(env, job_id) == JobStatus.CANCELED.value


def test_step_hook_moves_dispatching_to_running(env):
    _add_worker(env, "wc11")
    scheduler = _make_scheduler(env, FakeBackend())
    job_id = _submit(env)
    scheduler.tick()
    scheduler.on_step(job_id, JobStep.COLLECT)
    with env["db"].read_session() as session:
        row = JobRepository().get(session, job_id)
    assert row.status == JobStatus.RUNNING.value
    assert row.step == JobStep.COLLECT.value


def test_queue_view_reports_position(env):
    _add_worker(env, "wc11")
    service = JobService(env["db"])
    first = _submit(env)
    second = _submit(env)

    assert service.queue_view(first).position == 1
    view = service.queue_view(second)
    assert view.position == 2 and view.ahead == 1


def test_agent_and_ssh_share_the_same_queue(env):
    """Agent 节点与 SSH 节点可同时各跑钉在自己身上的任务。"""
    ssh_id = _add_worker(env, "wc11-ssh")
    agent_id = _add_agent(env, "agent-1", versions=("11.0",))
    backend = FakeBackend(kind="agent")
    # FakeBackend.supports 只认 agent；给 ssh 也挂同一假后端
    scheduler = _make_scheduler(env, backend)
    scheduler._backends["ssh"] = backend

    first = _submit(env, preferred_worker_id=ssh_id)
    second = _submit(env, preferred_worker_id=agent_id)
    report = scheduler.tick()
    assert len(report.dispatched) == 2
    kinds = {task.worker_kind for task in backend.submitted}
    assert kinds == {"ssh", "agent"}

def test_busy_queue_does_not_starve_another_worker(env):
    a, b = _add_worker(env, "a"), _add_worker(env, "b")
    scheduler = _make_scheduler(env, FakeBackend())
    _submit(env, preferred_worker_id=a)
    scheduler.tick()
    for _ in range(100):
        _submit(env, preferred_worker_id=a)
    other = _submit(env, preferred_worker_id=b)
    assert scheduler.tick().dispatched == [other]


def test_local_slots_release_in_reverse_order(env):
    worker = _add_worker(env, "local")
    with env["db"].write_session() as session:
        row = WorkerRepository().get(session, worker)
        row.kind, row.concurrency = "local", 2
    scheduler = _make_scheduler(env, FakeBackend(kind="local"))
    jobs = [_submit(env) for _ in range(3)]
    first = scheduler.tick().dispatched
    assert len(first) == 2
    assert not scheduler.tick().dispatched
    scheduler.on_finished(first[1], ok=False, error="test")
    assert scheduler.tick().dispatched == list(set(jobs) - set(first))
    scheduler.on_finished(first[0], ok=False, error="test")
    assert env["registry"].list_workers()[0]["running_count"] == 1
    scheduler.on_finished(next(iter(set(jobs) - set(first))), ok=False, error="test")
    assert env["registry"].list_workers()[0]["status"] == "online"
