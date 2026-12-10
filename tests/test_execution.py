"""执行层：日志总线（落库/补发/分发）与四步执行器。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from wind_modeling.core.job import JobStep
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository, LogRepository
from wind_modeling.session import ModelingSession
from wind_modeling.execution import LogBus, ModelingRunner, RunRequest
from wind_modeling.execution.runner import CancelToken
from wind_modeling.services import JobService
from wind_modeling.services.job_service import StoredFile


@pytest.fixture()
def db(tmp_path: Path):
    database = create_database(f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}")
    yield database
    database.dispose()


def _job(db, version: str = "11.0") -> str:
    from wind_modeling.core.job import JobRequest

    return JobService(db).create(
        JobRequest(
            requested_version=version,
            preferred_worker_id="worker-test",
            model_classes=("ext.Foo",),
        ),
        [StoredFile(rel_path="Foo.java", size=10)],
    )["id"]


# --------------------------------------------------------------------------- #
# LogBus
# --------------------------------------------------------------------------- #
def test_logbus_persists_with_monotonic_seq(db) -> None:
    bus = LogBus(db)
    job_id = _job(db)
    bus.submit(job_id, "第一行", "info", "prepare")
    bus.submit(job_id, "出错了", "error", "generate")
    bus.submit(job_id, "   ")  # 空白行不入库
    bus._drain_sync()

    with db.read_session() as session:
        rows = LogRepository().tail(session, job_id)
    assert [row.seq for row in rows] == [1, 2]
    assert [row.level for row in rows] == ["info", "error"]
    with db.read_session() as session:
        assert JobRepository().get(session, job_id).log_count == 2


def test_logbus_backlog_for_reconnect(db) -> None:
    """前端刷新 / 断线重连：按 since_seq 拿回历史日志。"""
    bus = LogBus(db)
    job_id = _job(db)
    for index in range(5):
        bus.submit(job_id, f"line-{index}", "info", "upload")
    bus._drain_sync()

    assert [item["message"] for item in bus.backlog(job_id, since_seq=2)] == [
        "line-2",
        "line-3",
        "line-4",
    ]
    assert all(item["backlog"] for item in bus.backlog(job_id))


def test_logbus_fans_out_to_subscribers(db) -> None:
    async def scenario() -> None:
        bus = LogBus(db)
        await bus.start()
        job_id = _job(db)
        subscription = bus.subscribe(job_id)
        bus.submit(job_id, "实时一行", "success", "collect")
        received = await asyncio.wait_for(subscription.queue.get(), timeout=3)
        assert received["message"] == "实时一行"
        assert received["level"] == "success"
        assert received["job_id"] == job_id
        assert bus.subscriber_count(job_id) == 1
        bus.unsubscribe(subscription)
        assert bus.subscriber_count(job_id) == 0
        await bus.stop()

    asyncio.run(scenario())


def test_logbus_sink_isolated_per_job(db) -> None:
    """两个任务同时跑，日志不会串台（这是老实现最大的坑）。"""
    bus = LogBus(db)
    first = _job(db)
    second = _job(db)
    steps = {"first": "prepare", "second": "generate"}
    sink_a = bus.sink(first, step_getter=lambda: steps["first"])
    sink_b = bus.sink(second, step_getter=lambda: steps["second"])
    sink_a("info", "A 的日志")
    sink_b("info", "B 的日志")
    bus._drain_sync()

    with db.read_session() as session:
        logs = LogRepository()
        assert [row.message for row in logs.tail(session, first)] == ["A 的日志"]
        assert [row.step for row in logs.tail(session, first)] == ["prepare"]
        assert [row.message for row in logs.tail(session, second)] == ["B 的日志"]
        assert [row.step for row in logs.tail(session, second)] == ["generate"]


def test_logbus_isolates_ghost_job_logs(db) -> None:
    """幽灵任务 ID（任务行不存在）不得连累其他任务的日志。"""
    bus = LogBus(db)
    real = _job(db)
    bus.submit("GHOST-JOB-ID-NOT-IN-DB", "幽灵日志", "error")
    bus.submit(real, "正常日志", "info")
    bus._drain_sync()

    with db.read_session() as session:
        rows = LogRepository().tail(session, real)
    assert [row.message for row in rows] == ["正常日志"]
    assert bus.dropped == 1


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #
def _fake_session() -> ModelingSession:
    """真实 ``ModelingSession``（不连 SSH：引擎函数在测试里已被替换）。"""
    return ModelingSession(
        hostname="fake",
        username="tester",
        password="x",
        wt_home="/ptc/Windchill_11.0/Windchill",
        local_root="data/uploads",
        local_base="data/results",
        model_classes=["ext.app.Foo"],
    )


def _patch_stages(
    monkeypatch, *, fail_at: str = "", steps: list = None, cleanup_ok: bool = True
) -> list:
    """替换 ``wind_modeling.session`` 的四个门面函数（runner 实际调用的对象）。

    假实现**严格校验契约**，防止这类问题再次漏网：
    - 入参必须是 ``ModelingSession``（位置参数）；
    - 返回必须是 dict 且含 ``ok``（runner 会 ``result.get("ok")``）。
    历史上曾出现「runner 直连 engine.steps」导致参数与返回值双重不匹配。
    """
    import wind_modeling.session as api

    recorded: list[str] = []
    calls: list[dict] = []

    def make(name: str):
        def _fn(session):
            if not hasattr(session, "_kwargs"):
                raise TypeError(f"{name} 期望 ModelingSession，收到 {type(session).__name__}")
            calls.append({"name": name, "session": session})
            recorded.append(name)
            if steps is not None:
                steps.append(name)
            if fail_at == name:
                return {"ok": False, "step": name, "error": f"{name} 故意失败"}
            return {"ok": True, "step": name}

        return _fn

    for attr, name in (
        ("prepare", "prepare"),
        ("upload", "upload"),
        ("generate", "generate"),
        ("collect", "collect"),
    ):
        monkeypatch.setattr(api, attr, make(name))

    def _cleanup(session):
        calls.append({"name": "cleanup", "session": session})
        recorded.append("cleanup")
        if cleanup_ok:
            return {"ok": True, "step": "cleanup"}
        return {"ok": False, "step": "cleanup", "error": "远程清理故意失败"}

    def _cleanup_packages(session):
        calls.append({"name": "cleanup_packages", "session": session})
        recorded.append("cleanup_packages")
        return {"ok": True, "step": "cleanup_packages"}

    monkeypatch.setattr(api, "cleanup", _cleanup)
    monkeypatch.setattr(api, "cleanup_packages", _cleanup_packages)
    _patch_stages.calls = calls  # type: ignore[attr-defined]
    return recorded


def _request(job_id: str = "J1") -> RunRequest:
    return RunRequest(
        job_id=job_id,
        model_classes=("ext.Foo",),
        upload_dir="data/uploads/J1",
        result_dir="data/results/J1",
        session=_fake_session(),
    )


def test_runner_runs_four_steps_in_order(monkeypatch) -> None:
    recorded = _patch_stages(monkeypatch)
    seen_steps: list[str] = []
    logs: list[tuple[str, str]] = []
    runner = ModelingRunner(
        on_log=lambda level, message, step: logs.append((level, message)),
        on_step=lambda step: seen_steps.append(step.value),
    )

    result = runner.run(_request())

    assert result.ok is True
    assert recorded == ["prepare", "upload", "generate", "collect", "cleanup"]
    assert seen_steps == ["prepare", "upload", "generate", "collect"]
    assert result.step is JobStep.DONE
    assert result.cleanup_error is None
    assert any(level == "success" for level, _ in logs)
    assert runner.current_step is JobStep.DONE


def test_runner_runs_package_cleanup_when_prefixes_set(monkeypatch) -> None:
    recorded = _patch_stages(monkeypatch)
    req = _request()
    req.session.cleanup_prefixes = ["ext"]
    result = ModelingRunner().run(req)
    assert result.ok is True
    assert "cleanup" in recorded
    assert "cleanup_packages" in recorded


def test_runner_stops_at_failing_step(monkeypatch) -> None:
    recorded = _patch_stages(monkeypatch, fail_at="generate")
    runner = ModelingRunner()
    result = runner.run(_request())

    assert result.ok is False
    assert result.step is JobStep.GENERATE
    assert "generate 故意失败" in (result.error or "")
    assert recorded == ["prepare", "upload", "generate", "cleanup"]  # 失败后仍清理
    assert result.cleanup_error is None


def test_runner_survives_stage_exception(monkeypatch) -> None:
    import wind_modeling.session as api

    def _boom(_session):
        raise RuntimeError("SSH 断了")

    monkeypatch.setattr(api, "prepare", _boom)
    monkeypatch.setattr(api, "cleanup", lambda _s: {"ok": True, "step": "cleanup"})
    monkeypatch.setattr(
        api, "cleanup_packages", lambda _s: {"ok": True, "step": "cleanup_packages"}
    )
    result = ModelingRunner().run(_request())
    assert result.ok is False
    assert "SSH 断了" in (result.error or "")


def test_runner_cleanup_failure_keeps_original_result(monkeypatch) -> None:
    recorded = _patch_stages(monkeypatch, cleanup_ok=False)
    result = ModelingRunner().run(_request())
    assert result.ok is True
    assert result.cleanup_error == "远程清理故意失败"
    assert "cleanup" in recorded


def test_runner_honors_cancel_between_steps(monkeypatch) -> None:
    recorded = _patch_stages(monkeypatch, steps=[])
    token = CancelToken()
    runner = ModelingRunner(cancel=token)

    # 在第一步结束后取消
    import wind_modeling.session as api

    original = api.prepare

    def _prepare_then_cancel(session):
        result = original(session)
        token.cancel()
        return result

    monkeypatch.setattr(api, "prepare", _prepare_then_cancel)
    result = runner.run(_request())

    assert result.ok is False
    assert "取消" in (result.error or "")
    assert recorded == ["prepare", "cleanup"]  # 取消后仍清理；后续步骤没执行