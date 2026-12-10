"""????????????????"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import select

from wind_modeling.core.errors import JobStateError
from wind_modeling.db import Database, create_database
from wind_modeling.db.models import WorkerRow
from wind_modeling.db.repositories import JobRepository, WorkerRepository
from wind_modeling.services import WorkerRegistry


@dataclass
class FakeServer:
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


def test_delete_idle_worker(db: Database) -> None:
    workers = WorkerRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        worker_id = workers.get_by_source_key(session, "ssh:wc11").id

    registry = WorkerRegistry(db)
    deleted = registry.delete_worker(worker_id)
    assert deleted is not None
    assert deleted["id"] == worker_id

    with db.read_session() as session:
        assert session.get(WorkerRow, worker_id) is None
        assert list(session.scalars(select(WorkerRow))) == []


def test_delete_busy_worker_rejected(db: Database) -> None:
    workers, jobs = WorkerRepository(), JobRepository()
    with db.write_session() as session:
        workers.sync_managed(session, servers=[FakeServer("wc11")])
        worker_id = workers.get_by_source_key(session, "ssh:wc11").id
        job_id = jobs.create(session, requested_version="11.0").id
        assert workers.attach_job(session, worker_id, job_id)

    registry = WorkerRegistry(db)
    with pytest.raises(JobStateError):
        registry.delete_worker(worker_id)

    with db.read_session() as session:
        assert session.get(WorkerRow, worker_id) is not None


def test_delete_missing_returns_none(db: Database) -> None:
    assert WorkerRegistry(db).delete_worker("no-such") is None
