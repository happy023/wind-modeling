"""持久化层：迁移、幂等同步、原子抢占、日志序号、注册码核销。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from wind_modeling.core.errors import JobStateError, PairingError
from wind_modeling.core.job import JobStatus
from wind_modeling.core.logs import LogEvent, LogLevel
from wind_modeling.core.worker import WorkerCapabilities
from wind_modeling.db import Database, create_database
from wind_modeling.db.base import utcnow
from wind_modeling.db.migrations import CURRENT_VERSION, current_version
from wind_modeling.db.models import PairingCodeRow, WorkerRow
from wind_modeling.db.repositories import (
    FileRepository,
    JobRepository,
    LogRepository,
    PairingRepository,
    WorkerRepository,
)
from wind_modeling.services import WorkerRegistry


@dataclass
class FakeServer:
    """``modeling.servers.yaml`` 里一台机器的最小投影。"""

    id: str
    label: str = ""
    wt_home: str = "/ptc/Windchill_11.0/Windchill"
    wc_versions: tuple[str, ...] = ("11.0",)
    os: str = "linux"
    concurrency: int = 1
    enabled: bool = True

    def display_label(self) -> str:
        return (self.label or self.id).strip() or self.id


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = create_database(f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}")
    yield database
    database.dispose()


def test_migration_is_idempotent(tmp_path: Path) -> None:
    database = create_database(f"sqlite+pysqlite:///{(tmp_path / 'm.db').as_posix()}")
    assert current_version(database) == CURRENT_VERSION()
    database.create_all()  # 重复执行不报错、不重建
    assert current_version(database) == CURRENT_VERSION()
    database.dispose()


def test_sync_managed_servers_is_idempotent(db: Database) -> None:
    workers = WorkerRepository()
    servers = [
        FakeServer("wc11", label="WC11"),
        FakeServer("wc10", wc_versions=("10.2",), os="windows"),
    ]
    with db.write_session() as session:
        first = workers.sync_managed(session, servers=servers)
    assert sorted(first["created"]) == ["wc10", "wc11"]

    with db.write_session() as session:
        second = workers.sync_managed(session, servers=servers)
    assert second["created"] == []
    assert sorted(second["updated"]) == ["wc10", "wc11"]

    with db.read_session() as session:
        assert len(session.scalars(select(WorkerRow)).all()) == 2  # 无重复节点


def test_sync_disables_removed_servers_but_keeps_history(db: Database) -> None:
    workers = WorkerRepository()
    with db.write_session() as session:
        workers.sync_managed(
            session, servers=[FakeServer("wc11"), FakeServer("wc12", wc_versions=("12.0",))]
        )
    with db.write_session() as session:
        result = workers.sync_managed(session, servers=[FakeServer("wc11")])
    assert result["removed"] == ["ssh:wc12"]
    with db.read_session() as session:
        removed = workers.get_by_source_key(session, "ssh:wc12")
        assert removed is not None and removed.enabled is False


def test_sync_does_not_disturb_running_jobs(db: Database) -> None:
    """重启同步只更新静态字段，不能把正在执行的任务踢掉。"""
    workers, jobs = WorkerRepository(), JobRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        worker_id = workers.get_by_source_key(session, "ssh:wc11").id
        job_id = jobs.create(session, requested_version="11.0", model_classes=["ext.Foo"]).id
        assert workers.attach_job(session, worker_id, job_id)
        assert jobs.transition(
            session,
            job_id,
            from_statuses=[JobStatus.QUEUED],
            to_status=JobStatus.DISPATCHING,
            worker_id=worker_id,
        )

    with db.write_session() as session:  # 模拟重启后再次同步
        workers.sync_managed(session, servers=[FakeServer("wc11", label="改名了")])

    with db.read_session() as session:
        row = session.get(WorkerRow, worker_id)
        assert row.current_job_id == job_id
        assert row.label == "改名了"


def test_attach_job_is_atomic(db: Database) -> None:
    """两个调度者抢同一节点，只有先到者成功。"""
    workers, jobs = WorkerRepository(), JobRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        worker_id = workers.get_by_source_key(session, "ssh:wc11").id
        first_job = jobs.create(session, requested_version="11.0").id
        second_job = jobs.create(session, requested_version="11.0").id

    with db.write_session() as session:
        assert workers.attach_job(session, worker_id, first_job) is True
    with db.write_session() as session:
        assert workers.attach_job(session, worker_id, second_job) is False

    with db.write_session() as session:
        workers.detach_job(session, worker_id)
        assert workers.attach_job(session, worker_id, second_job) is True


def test_transition_is_guarded_by_expected_status(db: Database) -> None:
    jobs = JobRepository()
    with db.write_session() as session:
        job_id = jobs.create(session, requested_version="11.0").id
    with db.write_session() as session:  # queued 不能直接跳到 running（领域规则拦截）
        with pytest.raises(JobStateError):
            jobs.transition(
                session, job_id, from_statuses=[JobStatus.QUEUED], to_status=JobStatus.RUNNING
            )
    with db.write_session() as session:
        assert jobs.transition(
            session, job_id, from_statuses=[JobStatus.QUEUED], to_status=JobStatus.DISPATCHING
        ) is True
    with db.write_session() as session:
        assert jobs.transition(
            session, job_id, from_statuses=[JobStatus.DISPATCHING], to_status=JobStatus.RUNNING
        ) is True
    with db.write_session() as session:
        assert jobs.transition(
            session, job_id, from_statuses=[JobStatus.RUNNING], to_status=JobStatus.SUCCEEDED
        ) is True
        assert jobs.transition(  # 已终结：条件更新不命中 → False
            session, job_id, from_statuses=[JobStatus.RUNNING], to_status=JobStatus.FAILED
        ) is False


def test_queue_order_is_priority_then_fifo(db: Database) -> None:
    jobs = JobRepository()
    with db.write_session() as session:
        first = jobs.create(session, requested_version="11.0").id
        second = jobs.create(session, requested_version="11.0").id
        jobs.create(session, requested_version="11.0", priority=5)
        queued = jobs.next_queued(session)

    assert queued[0].priority == 5, "高优先级插队"
    assert [row.id for row in queued[1:]] == [first, second], "同优先级按入队顺序"


def test_queue_positions_are_version_scoped(db: Database) -> None:
    jobs = JobRepository()
    with db.write_session() as session:
        a = jobs.create(session, requested_version="11.0")
        b = jobs.create(session, requested_version="11.0")
        jobs.create(session, requested_version="12.0")
        positions_11 = jobs.queue_positions(session, requested_version="11.0")

    assert positions_11 == {a.id: 1, b.id: 2}
    with db.read_session() as session:
        assert jobs.counts_by_status(session).get("queued") == 3
        assert jobs.counts_by_version(session)["12.0"]["queued"] == 1


def test_log_seq_is_monotonic_per_job(db: Database) -> None:
    jobs, logs = JobRepository(), LogRepository()
    with db.write_session() as session:
        job_id = jobs.create(session, requested_version="11.0").id
    with db.write_session() as session:
        first = logs.append_many(
            session,
            job_id,
            [
                LogEvent(job_id=job_id, message="第一行", level=LogLevel.INFO),
                LogEvent(job_id=job_id, message="第二行", level=LogLevel.SUCCESS),
            ],
        )
    with db.write_session() as session:
        second = logs.append_many(session, job_id, [LogEvent(job_id=job_id, message="第三行")])

    assert first == [1, 2]
    assert second == [3]
    with db.read_session() as session:
        assert [row.seq for row in logs.tail(session, job_id, since_seq=1)] == [2, 3]
        assert logs.tail(session, job_id, levels=["success"])[0].message == "第二行"


def test_cancel_queued_job_directly(db: Database) -> None:
    jobs = JobRepository()
    with db.write_session() as session:
        queued = jobs.create(session, requested_version="11.0")
        jobs.create(session, requested_version="11.0")
        assert jobs.request_cancel(session, queued.id) is True
        assert jobs.request_cancel(session, queued.id) is False  # 已终结
    with db.read_session() as session:
        from wind_modeling.db.models import JobRow

        assert session.get(JobRow, queued.id).status == JobStatus.CANCELED.value


def test_files_repository(db: Database) -> None:
    jobs, files = JobRepository(), FileRepository()
    with db.write_session() as session:
        job_id = jobs.create(session, requested_version="11.0").id
        files.add_many(
            session,
            job_id,
            role="input",
            files=[("Foo.java", 128, "a" * 64), ("Bar.java", 256, "b" * 64)],
        )
    with db.read_session() as session:
        assert [row.rel_path for row in files.list(session, job_id)] == ["Bar.java", "Foo.java"]
        assert files.total_size(session, job_id) == 384


def test_pairing_code_is_single_use(db: Database) -> None:
    pairing = PairingRepository()
    with db.write_session() as session:
        pairing.create(session, code="WM-1", label="李工", allowed_versions=["11.0"])
    with db.write_session() as session:
        row = pairing.consume(session, code="WM-1", worker_id="W1", requested_versions=["11.0"])
        assert (row.uses, row.worker_id) == (1, "W1")
    with db.write_session() as session:
        with pytest.raises(PairingError):
            pairing.consume(session, code="WM-1", worker_id="W2", requested_versions=["11.0"])


def test_pairing_code_version_scope_and_expiry(db: Database) -> None:
    pairing = PairingRepository()
    with db.write_session() as session:
        pairing.create(session, code="WM-2", allowed_versions=["11.0"])
    with db.write_session() as session:
        with pytest.raises(PairingError):
            pairing.consume(session, code="WM-2", worker_id="W3", requested_versions=["12.0"])
    with db.write_session() as session:
        pairing.create(session, code="WM-3")
        row = session.get(PairingCodeRow, "WM-3")
        row.expires_at = utcnow() - timedelta(days=2)
    with db.write_session() as session:
        with pytest.raises(PairingError):
            pairing.consume(session, code="WM-3", worker_id="W4")


def test_register_agent_and_available_versions(db: Database) -> None:
    workers = WorkerRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        workers.register_agent(
            session,
            worker_id="A1",
            label="我的 WC12",
            capabilities=WorkerCapabilities(wc_versions=("12.0",), os="windows", wt_home="C:/ptc"),
        )
    with db.read_session() as session:
        assert {row.kind for row in workers.list(session)} == {"ssh", "agent"}

    registry = WorkerRegistry(db)
    versions = {item["version"]: item["workers"] for item in registry.available_versions()}
    assert versions == {"11.0": 1, "12.0": 1}


def test_recover_on_startup_marks_lost(db: Database) -> None:
    registry = WorkerRegistry(db)
    workers, jobs = WorkerRepository(), JobRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        worker_id = workers.get_by_source_key(session, "ssh:wc11").id
        job_id = jobs.create(session, requested_version="11.0").id
        workers.attach_job(session, worker_id, job_id)
        jobs.transition(
            session,
            job_id,
            from_statuses=[JobStatus.QUEUED],
            to_status=JobStatus.DISPATCHING,
            worker_id=worker_id,
        )

    assert registry.recover_on_startup() == {"lost": [job_id]}
    with db.read_session() as session:
        assert session.get(WorkerRow, worker_id).current_job_id is None


def test_stale_agents_are_reaped(db: Database) -> None:
    workers = WorkerRepository()
    with db.write_session() as session:
        workers.register_agent(
            session,
            worker_id="A1",
            label="A1",
            capabilities=WorkerCapabilities(wc_versions=("11.0",)),
        )
        row = workers.get(session, "A1")
        row.last_heartbeat = utcnow() - timedelta(minutes=10)  # 模拟掉线

    registry = WorkerRegistry(db)
    assert registry.reap_stale_agents(timeout_seconds=30) == ["A1"]
    with db.read_session() as session:
        assert workers.get(session, "A1").status == "offline"


def test_free_candidates_match_requested_version(db: Database) -> None:
    workers = WorkerRepository()
    with db.write_session() as session:
        workers.sync_managed(
            session,
            servers=[
                FakeServer("wc11", wc_versions=("11.0",)),
                FakeServer("wc12", wc_versions=("12.0",)),
            ],
        )
        matches = workers.free_candidates(session, requested_version="12.0")
        assert [row.source_key for row in matches] == ["ssh:wc12"]