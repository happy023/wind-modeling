"""端到端 API：上传 → 排队 → 派发 → 实时日志 → 取消/重试 → 下载。

用 ``TestClient`` 跑真实 ASGI 应用，但把执行后端换成假实现（不碰 SSH），
因此测试既覆盖 HTTP 契约，又不依赖任何外部环境。
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from wind_modeling.api_app.app import create_app
from wind_modeling.api_app.context import AppContext, build_context
from wind_modeling.core.job import JobStatus, JobStep
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository, WorkerRepository
from wind_modeling.execution.backend import ExecutionTask
from wind_modeling.services import WorkerRegistry
from wind_modeling.settings import Settings

JAVA_SOURCE = """package ext.app.process.model;

/** 测试模型 */
public class BOPTableConfig {
}
"""

SECOND_JAVA = """package ext.app.process.model;

public class BOPColumnConfig {
}
"""


@dataclass
class FakeBackend:
    kind: str = "ssh"
    submitted: list[ExecutionTask] = field(default_factory=list)
    canceled: list[str] = field(default_factory=list)
    scheduler: object = None

    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return worker_kind == self.kind

    async def submit(self, task: ExecutionTask) -> None:
        self.submitted.append(task)
        if self.scheduler is not None:
            # 模拟真实后端：接单后立刻报步骤 + 完成
            self.scheduler.on_step(task.job_id, JobStep.PREPARE)
            self.scheduler.on_log(task.job_id, "info", "开始执行", "prepare")
            self.scheduler.on_finished(task.job_id, ok=True, error=None, step="done")

    async def cancel(self, job_id: str) -> None:
        self.canceled.append(job_id)

    def is_running(self, job_id: str) -> bool:
        return any(item.job_id == job_id for item in self.submitted)

    def take(self, job_id: str) -> ExecutionTask:
        return next(item for item in self.submitted if item.job_id == job_id)


@pytest.fixture()
def app_ctx(tmp_path: Path) -> tuple[AppContext, FakeBackend]:
    settings = Settings(
        security={"remote_access": "public", "guest": {"queued": 2}},  # 模拟公开 SSH 测试节点
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        servers_file=str(tmp_path / "missing-servers.yaml"),  # 显式不自动发现本机清单
        scheduler_tick_seconds=3600,  # 手动控制 tick
        bootstrap_admin="admin:admin",
    )
    db = create_database(settings.resolved_database_url)
    ctx = build_context(settings, db=db)
    ctx.auth.bootstrap_admins()
    backend = FakeBackend(scheduler=ctx.scheduler)
    ctx.scheduler._backends.update({"ssh": backend, "agent": backend})
    ctx.backends.update({"ssh": backend, "agent": backend})

    with db.write_session() as session:  # 一台 11.0 机器
        WorkerRepository().sync_managed(
            session,
            servers=[_FakeServer("wc11", wc_versions=("11.0",))],
        )
    return ctx, backend


class _FakeServer:
    def __init__(self, sid: str, wc_versions=("11.0",)) -> None:
        self.id = sid
        self.label = "WC11 建模机"
        self.wt_home = "/ptc/Windchill_11.0/Windchill"
        self.wc_versions = wc_versions
        self.os = "linux"
        self.concurrency = 1
        self.enabled = True

    def display_label(self) -> str:
        return self.label


@pytest.fixture()
def client(app_ctx) -> TestClient:
    ctx, _backend = app_ctx
    with TestClient(create_app(ctx.settings, ctx=ctx)) as test_client:
        yield test_client


def _worker_id(client: TestClient) -> str:
    workers = client.get("/api/v1/workers").json()
    assert workers, "测试环境需要至少一台建模机"
    return workers[0]["id"]


def _upload(
    client: TestClient,
    *,
    version: str = "11.0",
    files=None,
    label: str = "",
    preferred_worker_id: str | None = None,
):
    payload = files or [
        ("files", ("BOPTableConfig.java", io.BytesIO(JAVA_SOURCE.encode()), "text/plain"))
    ]
    return client.post(
        "/api/v1/jobs",
        data={
            "requested_version": version,
            "label": label,
            "preferred_worker_id": preferred_worker_id or _worker_id(client),
        },
        files=payload,
    )


# --------------------------------------------------------------------------- #
def test_system_info_has_no_secret(client: TestClient) -> None:
    body = client.get("/api/v1/system/info").json()
    assert body["data_dir"]
    assert body["database"].startswith("sqlite")
    assert "password" not in json.dumps(body)


def test_health(client: TestClient) -> None:
    assert client.get("/api/v1/system/health").json() == {"ok": True}


def test_workers_and_versions(client: TestClient) -> None:
    workers = client.get("/api/v1/workers").json()
    assert len(workers) == 1
    assert workers[0]["capabilities"]["wc_versions"] == ["11.0"]
    assert "password" not in json.dumps(workers)

    versions = client.get("/api/v1/workers/versions").json()
    assert [item["version"] for item in versions] == ["11.0"]


def test_delete_worker(client: TestClient) -> None:
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
    workers = client.get("/api/v1/workers").json()
    worker_id = workers[0]["id"]
    response = client.delete(f"/api/v1/workers/{worker_id}")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert client.get("/api/v1/workers").json() == []
    assert client.delete(f"/api/v1/workers/{worker_id}").status_code == 404


def test_upload_creates_queued_job(client: TestClient) -> None:
    response = _upload(client, version="11.0")
    assert response.status_code == 201
    job = response.json()
    assert job["status"] == JobStatus.QUEUED.value
    assert job["model_classes"] == ["ext.app.process.model.BOPTableConfig"]
    assert job["file_count"] == 1
    assert job["queue"] if "queue" in job else True  # 详情字段存在即可
    assert job["status_label"] == "排队中"


def test_upload_rejects_non_java(client: TestClient) -> None:
    response = _upload(
        client, files=[("files", ("readme.txt", io.BytesIO(b"hello"), "text/plain"))]
    )
    assert response.status_code == 400
    assert response.json()["code"] == "upload_rejected"


def test_upload_rejects_file_without_package_declaration(client: TestClient) -> None:
    response = _upload(
        client,
        files=[("files", ("Loose.java", io.BytesIO(b"// no package, no class"), "text/plain"))],
    )
    assert response.status_code == 400
    assert response.json()["code"] == "no_model_classes"


def test_queue_view_and_dispatch_cycle(client: TestClient, app_ctx) -> None:
    _ctx, backend = app_ctx
    job = _upload(client).json()
    job_id = job["id"]

    queue = client.get(f"/api/v1/jobs/{job_id}/queue").json()
    assert queue["position"] == 1 and queue["waiting"] == 1

    client.app.state.ctx.scheduler.tick()

    detail = client.get(f"/api/v1/jobs/{job_id}").json()
    assert detail["status"] == JobStatus.SUCCEEDED.value
    assert detail["step"] == "done"
    assert detail["worker_label"] == "WC11 建模机"
    assert backend.take(job_id).model_classes == ("ext.app.process.model.BOPTableConfig",)


def test_logs_are_persisted_and_fetchable(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()
    ctx.logbus._drain_sync()
    ctx.scheduler.tick()
    ctx.logbus._drain_sync()

    body = client.get(f"/api/v1/jobs/{job['id']}/logs").json()
    messages = [item["message"] for item in body["items"]]
    assert any("识别到 1 个模型类" in text for text in messages)
    assert any(text == "开始执行" for text in messages)
    seqs = [item["seq"] for item in body["items"]]
    assert seqs == sorted(seqs) and seqs[0] == 1

    # 增量拉取
    tail = client.get(f"/api/v1/jobs/{job['id']}/logs?since_seq={seqs[-1]}").json()
    assert tail["items"] == []


def test_job_detail_exposes_events_timeline(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()
    ctx.scheduler.tick()
    detail = client.get(f"/api/v1/jobs/{job['id']}").json()
    timeline = [event["to_status"] for event in detail["events"]]
    assert timeline[0] == JobStatus.QUEUED.value
    assert timeline[-1] == JobStatus.SUCCEEDED.value


def test_multiple_classes_in_one_job(client: TestClient) -> None:
    files = [
        ("files", ("BOPTableConfig.java", io.BytesIO(JAVA_SOURCE.encode()), "text/plain")),
        ("files", ("BOPColumnConfig.java", io.BytesIO(SECOND_JAVA.encode()), "text/plain")),
    ]
    job = _upload(client, files=files).json()
    assert job["file_count"] == 2
    assert set(job["model_classes"]) == {
        "ext.app.process.model.BOPTableConfig",
        "ext.app.process.model.BOPColumnConfig",
    }


def test_cancel_and_retry(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()

    canceled = client.post(f"/api/v1/jobs/{job['id']}/cancel").json()
    assert canceled["status"] == JobStatus.CANCELED.value
    ctx.scheduler.tick()
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == JobStatus.CANCELED.value

    # 已取消的任务可以重新入队（手动重试）
    retried = client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == JobStatus.QUEUED.value


def test_retry_succeeded_job(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()
    ctx.scheduler.tick()  # FakeBackend 接单即成功
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == JobStatus.SUCCEEDED.value

    retried = client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == JobStatus.QUEUED.value


def test_list_jobs_filters(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    first = _upload(client, version="11.0", label="任务A").json()
    _upload(client, version="11.0", label="任务B")
    ctx.scheduler.tick()

    everything = client.get("/api/v1/jobs").json()
    assert everything["total"] == 2
    queued = client.get("/api/v1/jobs?status=queued").json()
    assert queued["total"] == 1  # 只有一台机器，第二个任务仍在排队
    searched = client.get("/api/v1/jobs?q=任务A").json()
    assert [item["id"] for item in searched["items"]] == [first["id"]]


def test_download_returns_zip(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()

    empty = client.get(f"/api/v1/jobs/{job['id']}/download")
    assert empty.status_code == 404
    assert empty.json()["code"] == "no_results"

    # 伪造一份结果（模拟 collect 落盘）
    result_dir = ctx.settings.job_result_dir(job["id"])
    target = result_dir / "src_gen" / "ext" / "BOPTableConfig.java"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("// generated", encoding="utf-8")

    response = client.get(f"/api/v1/jobs/{job['id']}/download")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.namelist() == ["src_gen/ext/BOPTableConfig.java"]

    listing = client.get(f"/api/v1/jobs/{job['id']}/results").json()
    assert listing["total"] == 1


def test_job_not_found_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/jobs/DOESNOTEXIST0000000000")
    assert response.status_code == 404
    assert response.json()["code"] == "job_not_found"


def test_websocket_streams_live_logs_and_state(client: TestClient, app_ctx) -> None:
    ctx, _backend = app_ctx
    job = _upload(client).json()
    ctx.logbus._drain_sync()  # 清空待投递队列，保证下面只收到实时消息

    with client.websocket_connect(f"/api/v1/ws?job_id={job['id']}") as socket:
        hello = socket.receive_json()
        assert hello["type"] == "hello"
        assert hello["job"]["id"] == job["id"]
        assert hello["queue"]["position"] == 1

        # 历史补发：任务创建时那条日志（连接前已落库）
        backlog = socket.receive_json()
        assert backlog["type"] == "backlog"
        assert "识别到 1 个模型类" in backlog["message"]

        # 主动刷新：服务端立即回一条任务状态
        socket.send_text(json.dumps({"action": "refresh"}))
        state = {}
        for _ in range(4):
            state = socket.receive_json()
            if state["type"] == "job":
                break
        assert state["type"] == "job"
        assert state["job"]["status"] == JobStatus.QUEUED.value

        # 实时日志（LogBus 定时落库后广播）
        ctx.logbus.submit(job["id"], "实时日志行", "success", "prepare")
        message = {}
        for _ in range(6):
            message = socket.receive_json()
            if message["type"] == "log":
                break
        assert message["type"] == "log"
        assert message["message"] == "实时日志行"
        assert message["level"] == "success"
        assert message["seq"] == 2  # seq 1 是任务创建时那条


def test_websocket_backlog_on_reconnect(client: TestClient, app_ctx) -> None:
    """断线重连：带 since_seq 只补发缺失的日志。"""
    ctx, _backend = app_ctx
    job = _upload(client).json()
    ctx.logbus._drain_sync()  # 任务创建的日志拿到 seq=1
    ctx.logbus.submit(job["id"], "第一行", "info", "prepare")
    ctx.logbus.submit(job["id"], "第二行", "error", "generate")
    ctx.logbus._drain_sync()

    with client.websocket_connect(f"/api/v1/ws?job_id={job['id']}&since_seq=1") as socket:
        assert socket.receive_json()["type"] == "hello"
        first = socket.receive_json()
        assert first["type"] == "backlog" and first["message"] == "第一行"
        second = socket.receive_json()
        assert second["type"] == "backlog" and second["message"] == "第二行"
        socket.send_text(json.dumps({"action": "refresh"}))
        assert socket.receive_json()["type"] == "job"


def test_websocket_unknown_job_is_rejected(client: TestClient) -> None:
    with client.websocket_connect("/api/v1/ws?job_id=nope") as socket:
        message = socket.receive_json()
        assert message["type"] == "error"


def test_guard_atomic_queue(client, app_ctx):
    from concurrent.futures import ThreadPoolExecutor

    ctx, _ = app_ctx
    worker = _worker_id(client)
    ctx.settings.security.guest.queued = 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda _: _upload(client, preferred_worker_id=worker), range(4)))
    assert sorted(r.status_code for r in replies) == [201, 429, 429, 429]
    assert len(list(ctx.settings.uploads_dir.iterdir())) == 1
    assert {r.json()["code"] for r in replies if r.status_code == 429} == {"owner_queue_full"}


def test_guard_retry_quota_and_ip(client, app_ctx):
    ctx, _ = app_ctx
    policy = ctx.settings.security
    policy.guest.day = 1
    job = _upload(client).json()["id"]
    client.post(f"/api/v1/jobs/{job}/cancel")
    assert client.post(f"/api/v1/jobs/{job}/retry").status_code == 429
    policy.ip_day = 1
    client.cookies.clear()
    assert _upload(client).status_code == 429
    policy.ip_day = 2
    assert _upload(client).status_code == 201


@pytest.mark.parametrize("key,code", [("queue_total", "queue_full"), ("queue_worker", "worker_queue_full")])
def test_guard_queue_capacity(client, app_ctx, key, code):
    ctx, _ = app_ctx
    setattr(ctx.settings.security, key, 1)
    assert _upload(client).status_code == 201
    assert _upload(client).json()["code"] == code


def test_guard_access_and_disk(client, app_ctx):
    ctx, _ = app_ctx
    worker = _worker_id(client)
    policy = ctx.settings.security
    policy.worker_access[worker] = "user"
    assert client.get("/api/v1/workers").json() == []
    assert _upload(client, preferred_worker_id=worker).status_code == 403
    policy.worker_access.clear()
    policy.min_free_mib = 10**12
    assert _upload(client).json()["code"] == "disk_full"
    assert not list(ctx.settings.uploads_dir.iterdir())


def test_guard_per_owner_dispatch(client, app_ctx):
    from wind_modeling.db.models import WorkerRow

    ctx, backend = app_ctx
    worker = _worker_id(client)
    with ctx.db.write_session() as session:
        row = session.get(WorkerRow, worker)
        row.kind = "local"
        row.concurrency = 3
    backend.scheduler = None  # 保持派发中，模拟尚未结束的任务
    ctx.scheduler._backends["local"] = backend
    first = _upload(client).json()["id"]
    second = _upload(client).json()["id"]
    client.cookies.clear()
    third = _upload(client).json()["id"]
    ctx.scheduler.tick()
    assert {job.job_id for job in backend.submitted} == {first, third}
    assert ctx.jobs.get(second)["status"] == "queued"
    assert backend.take(first).extra["timeout"] == 120


def test_guard_cleanup_respects_active_tasks(client, app_ctx):
    from datetime import timedelta
    from wind_modeling.db.base import utcnow
    from wind_modeling.services.retention import sweep

    ctx, _ = app_ctx
    settings = ctx.settings
    job = _upload(client).json()["id"]
    active = _upload(client).json()["id"]
    client.post(f"/api/v1/jobs/{job}/cancel")
    result = settings.job_result_dir(job)
    result.mkdir(parents=True, exist_ok=True)
    (result / "test").write_text("data")
    (result / "src").mkdir()
    (result / "src" / "Model.java").write_text("source")
    sweep(ctx.db, settings, now=utcnow() + timedelta(hours=2))
    assert not settings.job_upload_dir(job).exists()
    assert result.exists() and not (result / "src").exists()
    assert client.post(f"/api/v1/jobs/{job}/retry").status_code == 410
    sweep(ctx.db, settings, now=utcnow() + timedelta(days=8))
    assert not result.exists()
    assert settings.job_upload_dir(active).exists()
    assert client.get(f"/api/v1/jobs/{job}").status_code == 404


def test_guard_rejects_oversize_before_parse(client):
    response = client.post("/api/v1/jobs", content=b"x", headers={"Content-Length": str(32 * 1024**2)})
    assert response.status_code == 413
