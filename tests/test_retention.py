"""产物保留策略：清理过期任务的上传件、结果与数据库记录。"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from wind_modeling.core.job import JobStatus
from wind_modeling.core.logs import LogEvent
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository, LogRepository
from wind_modeling.services.job_service import JobService, StoredFile
from wind_modeling.services.retention import RetentionService
from wind_modeling.settings import Settings
from wind_modeling.db.base import utcnow


@pytest.fixture()
def env(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        result_retention_days=7,
    )
    db = create_database(settings.resolved_database_url)
    yield db, settings
    db.dispose()


def _job(db, settings, *, status: JobStatus, age_days: int, files: bool = True) -> str:
    service = JobService(db)
    job = service.create(
        _request(),
        [StoredFile(rel_path="Foo.java", size=10, sha256="x")] if files else [],
    )
    job_id = job["id"]

    upload_dir = settings.job_upload_dir(job_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    (upload_dir / "Foo.java").write_text("class Foo{}", encoding="utf-8")
    result_dir = settings.job_result_dir(job_id)
    (result_dir / "src_gen").mkdir(parents=True, exist_ok=True)
    (result_dir / "src_gen" / "gen.java").write_text("// gen", encoding="utf-8")

    if status is not JobStatus.QUEUED:
        jobs = JobRepository()
        with db.write_session() as session:
            jobs.transition(
                session, job_id,
                from_statuses=[JobStatus.QUEUED],
                to_status=JobStatus.DISPATCHING,
            )
            if status in (JobStatus.RUNNING, JobStatus.SUCCEEDED, JobStatus.FAILED):
                # 领域表不允许 DISPATCHING→SUCCEEDED/FAILED 直跳，先经 RUNNING
                jobs.transition(
                    session, job_id,
                    from_statuses=[JobStatus.DISPATCHING],
                    to_status=JobStatus.RUNNING,
                )
            if status in (JobStatus.SUCCEEDED, JobStatus.FAILED):
                jobs.transition(
                    session, job_id,
                    from_statuses=[JobStatus.RUNNING],
                    to_status=status,
                )
            if status in (JobStatus.SUCCEEDED, JobStatus.FAILED):
                row = jobs.get(session, job_id)
                row.finished_at = utcnow() - timedelta(days=age_days)
    return job_id


def _request():
    from wind_modeling.core.job import JobRequest

    # 产品规则：提交任务必须指定建模机（job_service.create 强校验）
    return JobRequest(
        requested_version="11.0",
        preferred_worker_id="W-RETENTION-TEST",
        model_classes=("ext.Foo",),
    )


def test_old_finished_jobs_are_removed(env) -> None:
    db, settings = env
    old = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=30)
    fresh = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=1)

    report = RetentionService(db, settings).run_once()

    assert report["deleted"] == 1
    assert old in report["job_ids"]
    assert not settings.job_upload_dir(old).exists()
    assert not settings.job_result_dir(old).exists()

    from wind_modeling.core.errors import JobNotFound

    with pytest.raises(JobNotFound):
        JobService(db).get(old)

    assert settings.job_result_dir(fresh).exists(), "未过期的不该删"
    assert report["freed_bytes"] > 0


def test_running_and_queued_jobs_are_kept(env) -> None:
    db, settings = env
    _job(db, settings, status=JobStatus.RUNNING, age_days=90)
    _job(db, settings, status=JobStatus.QUEUED, age_days=90)

    report = RetentionService(db, settings).run_once()

    assert report["deleted"] == 0


def test_logs_are_deleted_with_job(env) -> None:
    db, settings = env
    job_id = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=30)
    logs = LogRepository()
    with db.write_session() as session:
        logs.append_many(session, job_id, [LogEvent(job_id=job_id, message="一行日志")])

    RetentionService(db, settings).run_once()

    with db.read_session() as session:
        assert logs.tail(session, job_id) == []


def test_disabled_retention(env) -> None:
    db, settings = env
    job_id = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=365)

    report = RetentionService(db, settings).run_once(retention_days=0)

    assert report["enabled"] is False
    assert settings.job_result_dir(job_id).exists()


def test_custom_retention_window(env) -> None:
    db, settings = env
    job_id = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=3)

    assert RetentionService(db, settings).run_once(retention_days=7)["deleted"] == 0
    assert RetentionService(db, settings).run_once(retention_days=1)["deleted"] == 1