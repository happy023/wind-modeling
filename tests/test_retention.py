"""历史任务和文件不自动过期。"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from wind_modeling.core.job import JobStatus
from wind_modeling.api_app.context import build_context
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository
from wind_modeling.services.job_service import JobService, StoredFile
from wind_modeling.settings import Settings
from wind_modeling.db.base import utcnow


@pytest.fixture()
def env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("WIND_MODELING_RESULT_RETENTION_DAYS", "1")
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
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


def test_old_jobs_survive_startup_with_legacy_setting(env) -> None:
    db, settings = env
    job_id = _job(db, settings, status=JobStatus.SUCCEEDED, age_days=365)
    ctx = build_context(settings, db=db).startup()
    assert not hasattr(ctx, "_janitor_loop")
    assert not hasattr(settings, "result_retention_days")
    assert ctx.jobs.get(job_id)["id"] == job_id
    assert (settings.job_upload_dir(job_id) / "Foo.java").is_file()
    assert (settings.job_result_dir(job_id) / "src_gen/gen.java").is_file()
